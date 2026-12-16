"""Verifalia email verification (optional, off by default).

Docs: https://verifalia.com/developers/email-verifications/creating-jobs (API v2.7).

* Only the daily free credits are used. Verifalia spends paid credit packs automatically
  when free credits run out, so ProspectAI reads `/credits/balance` before every check and
  stops when `freeCredits` cannot cover it; `creditPacks` are ignored.
* Jobs are submitted with the shortest retention (5 minutes) and the Standard quality
  level (1 credit per address).
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from prospectai.db.base import utcnow
from prospectai.db.enums import VerificationStatus
from prospectai.services.http_client import FetchResult, HttpError, SafeHttpClient
from prospectai.services.sources.hunter import Verification
from prospectai.services.sources.quota import Balance, QuotaExhaustedError, SourceError

BASE_URL = "https://api.verifalia.com/v2.7"
QUALITY = "Standard"
CREDITS_PER_CHECK = 1.0
CLASSIFICATIONS = {
    "deliverable": VerificationStatus.DELIVERABLE,
    "undeliverable": VerificationStatus.UNDELIVERABLE,
    "risky": VerificationStatus.RISKY,
    "unknown": VerificationStatus.UNKNOWN,
}
JOB_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def _error(result: FetchResult) -> SourceError:
    if result.status_code == 402:
        return QuotaExhaustedError("Verifalia says there are not enough free credits.")
    if result.status_code == 401:
        return SourceError("Verifalia rejected the user name or password. Check them in Settings.")
    if result.status_code == 403:
        return SourceError("This Verifalia user may not verify emails or read the balance.")
    if result.status_code == 429:
        return SourceError("Verifalia's rate limit was hit. Try again in a minute.")
    return SourceError(f"Verifalia answered with HTTP {result.status_code}.")


def _parse_timespan(value: Any) -> timedelta | None:
    """'hh:mm:ss' or 'd.hh:mm:ss'."""
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"(?:(\d+)\.)?(\d{1,2}):(\d{2}):(\d{2})(?:\.\d+)?", value.strip())
    if not match:
        return None
    days, hours, minutes, seconds = (int(g or 0) for g in match.groups())
    return timedelta(days=days, hours=hours, minutes=minutes, seconds=seconds)


class VerifaliaClient:
    def __init__(
        self,
        http: SafeHttpClient,
        username: str,
        password: str,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.http = http
        self.auth = (username, password)
        self._sleep = sleep

    def balance(self) -> Balance:
        try:
            result = self.http.get(
                f"{BASE_URL}/credits/balance",
                auth=self.auth,
                allow_http=False,
                follow_redirects=False,
                min_interval=0.2,
            )
        except HttpError as exc:
            raise SourceError(str(exc)) from exc
        if not result.ok:
            raise _error(result)
        data = result.json() or {}
        free = data.get("freeCredits")
        remaining = float(free) if isinstance(free, int | float) else 0.0
        reset_in = _parse_timespan(data.get("freeCreditsResetIn"))
        resets_at = utcnow() + reset_in if reset_in else None
        return Balance(
            remaining=remaining,
            resets_at=resets_at,
            plan=None,
            detail=f"{remaining:g} free credits left today",
        )

    def verify(self, address: str, polls: int = 4) -> Verification:
        body = {"entries": [{"inputData": address}], "quality": QUALITY, "retention": "0.00:05:00"}
        try:
            result = self.http.post_json(
                f"{BASE_URL}/email-validations?waitTime=20000",
                body,
                auth=self.auth,
                min_interval=0.2,
            )
            for _ in range(polls):
                if result.status_code != 202:
                    break
                job_id = str(((result.json() or {}).get("overview") or {}).get("id") or "")
                if not JOB_ID.fullmatch(job_id):
                    raise SourceError("Verifalia returned an unexpected job id.")
                self._sleep(2.0)
                result = self.http.get(
                    f"{BASE_URL}/email-validations/{job_id}",
                    params={"waitTime": 20000},
                    auth=self.auth,
                    allow_http=False,
                    follow_redirects=False,
                    min_interval=0.2,
                )
        except HttpError as exc:
            raise SourceError(str(exc)) from exc
        if result.status_code == 202:
            return Verification(VerificationStatus.UNKNOWN, "Verifalia", "Check still running.")
        if not result.ok:
            raise _error(result)
        return parse_job(result.json() or {})


def parse_job(job: dict[str, Any]) -> Verification:
    entries = job.get("entries")
    if isinstance(entries, dict):
        entries = entries.get("data")
    entry = entries[0] if isinstance(entries, list) and entries else {}
    classification = str(entry.get("classification") or "Unknown")
    status = str(entry.get("status") or "")
    result = CLASSIFICATIONS.get(classification.lower(), VerificationStatus.UNKNOWN)
    # Only a clean "Success" counts as deliverable. Catch-all servers stay risky.
    if result == VerificationStatus.DELIVERABLE and status != "Success":
        result = VerificationStatus.RISKY
    detail = classification + (f" ({status})" if status else "")
    return Verification(result, "Verifalia", detail[:300])
