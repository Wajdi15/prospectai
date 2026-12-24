"""CSV and JSON exports of prospects, with the same filters as the prospect list.

The CSV is a tracking sheet: one row per prospect, with no email addresses or phone numbers,
so it cannot feed a mail merge. The JSON export is complete: details, contacts, published
channels and all evidence with source URLs.

Spreadsheet programs run cell values that start with =, +, - or @ as formulas. Such values
are prefixed with an apostrophe so they are shown as text (CSV injection).
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.schemas.research_api import ProspectRow
from prospectai.services import prospect_queries
from prospectai.services.prospect_queries import ProspectQuery

EXPORT_FORMAT = "prospectai.prospects_export.v1"
MAX_EXPORT_ROWS = 5000
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")
CSV_COLUMNS = [
    ("id", "ID"),
    ("kind", "Kind"),
    ("status", "Status"),
    ("score_total", "Score"),
    ("title", "Title"),
    ("organization_name", "Organization"),
    ("country", "Country"),
    ("remote_policy", "Remote"),
    ("campaign_name", "Campaign"),
    ("source_name", "Source"),
    ("url", "URL"),
    ("posted_at", "Posted"),
    ("deadline_at", "Deadline"),
    ("evidence_count", "Evidence"),
    ("contact_count", "Contacts"),
    ("created_at", "Added"),
]


def safe_cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.date().isoformat()
    text = getattr(value, "value", value)
    text = str(text)
    if text.startswith(FORMULA_START):
        return "'" + text
    return text


def _rows(session: Session, query: ProspectQuery) -> Iterator[tuple[ProspectRow, str | None]]:
    statement = prospect_queries.filtered(session, query).limit(MAX_EXPORT_ROWS)
    for result in session.execute(statement):
        prospect = result[0]
        yield prospect_queries.to_row(*result), prospect.notes


def export_csv(session: Session, query: ProspectQuery) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow([title for _, title in CSV_COLUMNS] + ["Notes"])
    for row, notes in _rows(session, query):
        cells = [safe_cell(getattr(row, key)) for key, _ in CSV_COLUMNS]
        writer.writerow([*cells, safe_cell(notes)])
    # A byte order mark lets spreadsheet programs detect UTF-8.
    return "\ufeff" + buffer.getvalue()


def export_json(session: Session, query: ProspectQuery) -> dict[str, Any]:
    prospects = []
    for row, _ in _rows(session, query):
        detail = prospect_queries.prospect_detail(session, row.id)
        if detail is not None:
            prospects.append(detail.model_dump(mode="json"))
    return {
        "format": EXPORT_FORMAT,
        "exported_at": utcnow().isoformat(),
        "count": len(prospects),
        "limit": MAX_EXPORT_ROWS,
        "prospects": prospects,
    }


def filename(extension: str) -> str:
    return f"prospectai-prospects-{utcnow().strftime('%Y%m%d-%H%M')}.{extension}"
