"""Hard stops for optional providers. No quota number is hardcoded.

* Before every paid call, the provider's own balance endpoint (a free call) is read, and
  the call is refused if the free allowance does not cover the worst-case cost.
* A quota error from the provider blocks every further call until the provider's reset
  time, or the end of the period if it gave none.
* An optional local cap limits the number of paid calls per period.
* Calls are counted in `provider_usage` as soon as they are made.
"""

from __future__ import annotations

import calendar
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import QuotaPeriod
from prospectai.db.models import ProviderUsage


class SourceError(RuntimeError):
    """A source or provider call failed. Messages are safe to show and never hold secrets."""


class SourceUnavailableError(SourceError):
    """The source is turned off, not configured or not available."""


class QuotaExhaustedError(SourceError):
    pass


@dataclass(frozen=True)
class Balance:
    """What is left of the free allowance, as reported by the provider."""

    remaining: float | None
    resets_at: datetime | None
    plan: str | None
    detail: str


def period_bounds(period: QuotaPeriod, now: datetime) -> tuple[date, datetime | None]:
    """Start date of the current period and when it ends (UTC)."""
    today = now.astimezone(UTC).date()
    if period == QuotaPeriod.DAY:
        start = today
        end = datetime(today.year, today.month, today.day, tzinfo=UTC) + timedelta(days=1)
        return start, end
    if period == QuotaPeriod.MONTH:
        start = today.replace(day=1)
        days = calendar.monthrange(today.year, today.month)[1]
        return start, datetime(today.year, today.month, 1, tzinfo=UTC) + timedelta(days=days)
    return date(1970, 1, 1), None


class QuotaGuard:
    def __init__(
        self,
        session: Session,
        provider_id: str,
        period: QuotaPeriod,
        local_cap: int | None = None,
        now: Callable[[], datetime] = utcnow,
    ) -> None:
        self.session = session
        self.provider_id = provider_id
        self.period = period
        self.local_cap = local_cap
        self._now = now

    def usage(self) -> ProviderUsage:
        start, _ = period_bounds(self.period, self._now())
        row = self.session.scalars(
            sa.select(ProviderUsage).where(
                ProviderUsage.provider == self.provider_id,
                ProviderUsage.period == self.period,
                ProviderUsage.period_start == start,
            )
        ).first()
        if row is None:
            row = ProviderUsage(
                provider=self.provider_id,
                period=self.period,
                period_start=start,
                request_count=0,
                units_used=0,
                quota_limit=self.local_cap,
            )
            self.session.add(row)
            self.session.flush()
        row.quota_limit = self.local_cap
        return row

    def blocked_reason(self) -> str | None:
        row = self.usage()
        now = self._now()
        if row.exhausted_at is not None and (row.resets_at is None or now < row.resets_at):
            until = f" until {row.resets_at:%Y-%m-%d %H:%M} UTC" if row.resets_at else ""
            return f"The free quota is used up{until}. ProspectAI will not call it again before."
        if self.local_cap is not None and row.request_count >= self.local_cap:
            return (
                f"Your limit of {self.local_cap} calls for this "
                f"{self.period.value} is reached. Change it in Settings."
            )
        return None

    def ensure_available(self, cost: float, balance: Balance | None) -> None:
        reason = self.blocked_reason()
        if reason:
            raise QuotaExhaustedError(reason)
        if balance is not None and balance.remaining is not None and balance.remaining < cost:
            self.mark_exhausted(balance.resets_at)
            self.session.commit()
            raise QuotaExhaustedError(
                f"The free allowance does not cover this call ({balance.detail})."
            )

    def record_call(self, units: float = 0) -> None:
        row = self.usage()
        row.request_count += 1
        row.units_used += max(0, round(units))
        row.last_request_at = self._now()
        self.session.commit()

    def mark_exhausted(self, resets_at: datetime | None = None) -> None:
        row = self.usage()
        _, period_end = period_bounds(self.period, self._now())
        row.exhausted_at = self._now()
        row.resets_at = resets_at or period_end
        self.session.flush()
