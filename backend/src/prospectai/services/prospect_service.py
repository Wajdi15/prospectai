"""Changes to prospects made by the user: status and private notes.

Every status change is recorded as an activity, so the timeline shows what happened and when.
Nothing here contacts anyone: "contacted" and "applied" are notes the user makes.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.enums import ActivityKind, ProspectStatus
from prospectai.db.models import Activity, Prospect

STATUS_LABELS = {
    ProspectStatus.NEW: "New",
    ProspectStatus.REVIEWING: "Reviewing",
    ProspectStatus.SHORTLISTED: "Shortlisted",
    ProspectStatus.CONTACTED: "Contacted",
    ProspectStatus.APPLIED: "Applied",
    ProspectStatus.INTERVIEWING: "Interviewing",
    ProspectStatus.OFFER: "Offer",
    ProspectStatus.REJECTED: "Rejected",
    ProspectStatus.ARCHIVED: "Archived",
}


def _set_status(session: Session, prospect: Prospect, new_status: ProspectStatus) -> bool:
    old = prospect.status
    if old == new_status:
        return False
    prospect.status = new_status
    session.add(
        Activity(
            prospect_id=prospect.id,
            campaign_id=prospect.campaign_id,
            kind=ActivityKind.STATUS_CHANGE,
            description=f"{STATUS_LABELS[old]} → {STATUS_LABELS[new_status]}",
        )
    )
    return True


def update_prospect(session: Session, prospect: Prospect, changes: dict[str, Any]) -> Prospect:
    if changes.get("status") is not None:
        _set_status(session, prospect, ProspectStatus(changes["status"]))
    if "notes" in changes:
        notes = (changes["notes"] or "").strip()
        prospect.notes = notes or None
    session.commit()
    return prospect


def bulk_status(session: Session, ids: Sequence[int], new_status: ProspectStatus) -> int:
    prospects = session.scalars(sa.select(Prospect).where(Prospect.id.in_(set(ids))))
    updated = sum(_set_status(session, p, new_status) for p in prospects)
    session.commit()
    return updated
