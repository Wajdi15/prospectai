"""Which title of a person counts when startups and professors are imported.

A result can name one person several times: as "Professor of Computer Science" on their page, and
as "Contact for applications" on that of the group. The title with the best rank counts then,
whatever the order.

A later result can know more than the stored title, and somebody who has left must not be greeted
as the CTO. At a university it takes more: a professor who is also the dean or the contact for
applications is still the professor, and whether the office of the group is theirs depends on it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.enums import ProspectKind
from prospectai.db.models import Contact, Evidence
from prospectai.services.contact_order import has_left, leads_group, person_rank


@dataclass
class _Named:
    """What one result says about a person, and what was stored before."""

    item: int
    day: date
    stored_title: str | None
    was_decision_maker: bool
    last_day: date | None
    title: str | None = None
    title_day: date | None = None
    is_decision_maker: bool = False


class TitlesOfResult:
    """The titles that one result gives. Its items count as one page unless the days differ."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._named: dict[int, _Named] = {}

    def take(
        self,
        contact: Contact,
        kind: ProspectKind,
        *,
        item: int,
        title: str | None,
        is_decision_maker: bool,
        seen_at: datetime,
    ) -> None:
        """Store the title that counts now. Call it before the evidence is stored."""
        day = seen_at.astimezone(UTC).date()
        named = self._named.get(contact.id)
        if named is None or (named.item != item and day > named.day):
            named = _Named(
                item, day, contact.role_title, contact.is_decision_maker, self._last_day(contact)
            )
            self._named[contact.id] = named
        if named.title and named.item != item and day < named.day:
            return  # an older page of the same result

        def rank(title: str | None) -> int:
            return person_rank(kind, title, contact.organization.name)

        if title and (not named.title or rank(title) < rank(named.title)):
            named.title, named.title_day = title, day
        named.is_decision_maker = named.is_decision_maker or is_decision_maker
        if self._replaces_stored(named, kind):
            contact.role_title = named.title
            contact.is_decision_maker = named.is_decision_maker
        else:
            contact.role_title = named.stored_title or named.title
            contact.is_decision_maker = named.was_decision_maker or named.is_decision_maker

    @staticmethod
    def _replaces_stored(named: _Named, kind: ProspectKind) -> bool:
        if not named.title or named.title_day is None or named.title == named.stored_title:
            return False
        if named.last_day is not None and named.title_day < named.last_day:
            return False
        # "Dean" and "Contact for applications" end nothing.
        return kind != ProspectKind.PROFESSOR or leads_group(named.title) or has_left(named.title)

    def _last_day(self, contact: Contact) -> date | None:
        """The day of the newest stored page about this person."""
        last = self._session.scalar(
            sa.select(sa.func.max(Evidence.retrieved_at)).where(
                Evidence.contact_id == contact.id, Evidence.contact_channel_id.is_(None)
            )
        )
        return last.astimezone(UTC).date() if last else None
