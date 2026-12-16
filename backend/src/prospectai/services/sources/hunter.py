"""Hunter.io API v2 (optional, off by default). Docs: https://hunter.io/api-documentation/v2

Used for two things only:
* Domain Search with `provenance=found`: addresses Hunter saw on public pages, each with
  the pages it saw them on. Inferred (pattern-built) addresses are never requested or kept.
* Email Verifier: a deliverability check of an address ProspectAI already has.

The Email Finder is not used, because it can return the most likely address for a name.
Before every paid call the free `/account` endpoint is read; the call is refused when the
remaining allowance does not cover the worst case.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from prospectai.db.enums import VerificationStatus
from prospectai.services.http_client import FetchResult, HttpError, SafeHttpClient
from prospectai.services.normalize import (
    InvalidUrlError,
    is_free_mail_domain,
    is_valid_email,
    validate_public_url,
)
from prospectai.services.sources.quota import Balance, QuotaExhaustedError, SourceError

BASE_URL = "https://api.hunter.io/v2"
# Free plans reject limit + offset above 10 (API reference, checked 2026-12-15).
MAX_RESULTS = 10
MIN_INTERVAL = 0.5

STATUS_MAP = {
    "valid": VerificationStatus.DELIVERABLE,
    "invalid": VerificationStatus.UNDELIVERABLE,
    "accept_all": VerificationStatus.RISKY,
    "webmail": VerificationStatus.RISKY,
    "disposable": VerificationStatus.RISKY,
    "unknown": VerificationStatus.UNKNOWN,
}


@dataclass(frozen=True)
class HunterSource:
    uri: str
    last_seen_on: str | None


@dataclass(frozen=True)
class HunterEmail:
    value: str
    generic: bool
    first_name: str | None
    last_name: str | None
    position: str | None
    executive: bool
    sources: list[HunterSource] = field(default_factory=list)


@dataclass(frozen=True)
class Verification:
    status: VerificationStatus
    method: str
    detail: str


def _error(result: FetchResult) -> SourceError:
    if result.status_code == 429:
        return QuotaExhaustedError("Hunter says the plan's usage limit is reached.")
    if result.status_code == 401:
        return SourceError("Hunter rejected the API key. Check it in Settings.")
    if result.status_code == 403:
        return SourceError("Hunter's rate limit was hit. Try again in a minute.")
    if result.status_code == 451:
        return SourceError("Hunter declined: the person objected to processing.")
    return SourceError(f"Hunter answered with HTTP {result.status_code}.")


def _remaining(bucket: dict[str, Any]) -> float | None:
    """`remaining`, or `available - used` if only those are given (docs read 2026-12-16)."""
    remaining = bucket.get("remaining")
    if isinstance(remaining, int | float):
        return float(remaining)
    available, used = bucket.get("available"), bucket.get("used")
    if isinstance(available, int | float) and isinstance(used, int | float):
        return float(available - used)
    return None


def _parse_date(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


class HunterClient:
    def __init__(
        self, http: SafeHttpClient, api_key: str, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        self.http = http
        self._headers = {"X-API-KEY": api_key, "Accept": "application/json"}
        self._sleep = sleep

    def _get(self, path: str, params: dict[str, Any]) -> FetchResult:
        try:
            return self.http.get(
                f"{BASE_URL}{path}",
                params=params,
                headers=self._headers,
                allow_http=False,
                follow_redirects=False,
                min_interval=MIN_INTERVAL,
            )
        except HttpError as exc:
            raise SourceError(str(exc)) from exc

    def balance(self, pool: str) -> Balance:
        """`pool` is "searches" or "verifications". A shared credit pool wins if present."""
        result = self._get("/account", {})
        if not result.ok:
            raise _error(result)
        data = (result.json() or {}).get("data") or {}
        requests = data.get("requests") or {}
        bucket = requests.get("credits") or requests.get(pool) or {}
        remaining = _remaining(bucket)
        resets_at = _parse_date(data.get("reset_date"))
        plan = str(data.get("plan_name") or "") or None
        label = "credits" if "credits" in requests else pool
        if remaining is None:
            # Never spend without knowing the balance: the check is the hard stop.
            raise SourceError("Hunter did not report the remaining allowance, so no call was made.")
        detail = f"{remaining:g} {label} left" + (
            f", resets {resets_at:%Y-%m-%d}" if resets_at else ""
        )
        return Balance(remaining=remaining, resets_at=resets_at, plan=plan, detail=detail)

    def domain_search(self, domain: str, limit: int) -> list[HunterEmail]:
        limit = max(1, min(limit, MAX_RESULTS))
        result = self._get(
            "/domain-search", {"domain": domain, "limit": limit, "provenance": "found"}
        )
        if not result.ok:
            raise _error(result)
        emails = ((result.json() or {}).get("data") or {}).get("emails") or []
        return [email for raw in emails if (email := parse_email(raw, domain))]

    def verify(self, address: str, attempts: int = 3) -> Verification:
        for attempt in range(attempts):
            result = self._get("/email-verifier", {"email": address})
            if result.status_code in (202, 222) and attempt + 1 < attempts:
                self._sleep(5.0)
                continue
            if result.status_code in (202, 222):
                return Verification(
                    VerificationStatus.UNKNOWN, "Hunter", "Check still running; try later."
                )
            if not result.ok:
                raise _error(result)
            data = (result.json() or {}).get("data") or {}
            raw = str(data.get("status") or "unknown")
            status = STATUS_MAP.get(raw, VerificationStatus.UNKNOWN)
            score = data.get("score")
            detail = raw.replace("_", " ") + (f", score {score}" if score is not None else "")
            return Verification(status, "Hunter Email Verifier", detail)
        raise SourceError("Hunter did not finish the check.")  # pragma: no cover


def parse_email(raw: Any, domain: str) -> HunterEmail | None:
    """Keep only found addresses on the searched domain, with at least one current source."""
    if not isinstance(raw, dict) or raw.get("provenance") != "found":
        return None
    value = str(raw.get("value") or "").strip().lower()
    if not is_valid_email(value):
        return None
    email_domain = value.rsplit("@", 1)[1]
    if is_free_mail_domain(email_domain) or not (
        email_domain == domain or email_domain.endswith("." + domain)
    ):
        return None
    sources = []
    for source in raw.get("sources") or []:
        if not isinstance(source, dict) or source.get("still_on_page") is False:
            continue
        try:
            uri = validate_public_url(str(source.get("uri") or ""))
        except InvalidUrlError:
            continue
        sources.append(HunterSource(uri=uri, last_seen_on=source.get("last_seen_on")))
    if not sources:
        return None

    def text(key: str) -> str | None:
        value = raw.get(key)
        return str(value).strip()[:200] or None if value else None

    return HunterEmail(
        value=value,
        generic=raw.get("type") == "generic",
        first_name=text("first_name"),
        last_name=text("last_name"),
        position=text("position"),
        executive=raw.get("seniority") == "executive",
        sources=sources[:5],
    )
