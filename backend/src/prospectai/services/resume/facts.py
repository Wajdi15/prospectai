"""The fact bank: jobs, projects, degrees and the achievement statements under them.

Only approved facts can be used in a résumé. Imports add suggestions and never change a fact
that already exists, so edits survive a re-import and rejected suggestions stay rejected.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from urllib.parse import urlsplit

import sqlalchemy as sa
from sqlalchemy.orm import Session, selectinload

from prospectai.db.enums import FactKind, FactSource, FactStatus
from prospectai.db.models import FactEntry, FactStatement, UserProfile
from prospectai.schemas.facts import EntryIn, EntryUpdate, StatementIn, StatementUpdate
from prospectai.services.cv_extraction import SKILLS, find_skills
from prospectai.services.normalize import clean_text, normalize_name

MAX_STATEMENT = 500


class FactError(ValueError):
    pass


class FactNotFoundError(FactError):
    pass


@dataclass
class SuggestedStatement:
    text: str
    source_excerpt: str | None = None


@dataclass
class SuggestedEntry:
    kind: FactKind
    title: str
    source: FactSource
    source_ref: str | None
    organization: str | None = None
    location: str | None = None
    dates_text: str | None = None
    url: str | None = None
    technologies: list[str] = field(default_factory=list)
    statements: list[SuggestedStatement] = field(default_factory=list)


@dataclass
class ImportReport:
    entries_added: int
    statements_added: int
    skipped: int


def entry_key(kind: FactKind | str, title: str, organization: str | None) -> str:
    return f"{FactKind(kind).value}|{normalize_name(title)}|{normalize_name(organization or '')}"


def statement_key(text: str) -> str:
    return normalize_name(text)


def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item.casefold() not in seen:
            seen.add(item.casefold())
            result.append(item)
    return result


def _blank_to_none(value: str | None) -> str | None:
    if value is None:
        return None
    value = clean_text(value)
    return value or None


def _next_order(session: Session, model: type, column: sa.ColumnElement, scope: object) -> int:
    top = session.scalar(sa.select(sa.func.max(model.sort_order)).where(column == scope))  # type: ignore[attr-defined]
    return 0 if top is None else top + 1


def _find_entry(session: Session, profile_id: int, key: str) -> FactEntry | None:
    return session.scalar(
        sa.select(FactEntry).where(FactEntry.profile_id == profile_id, FactEntry.key == key)
    )


def _find_statement(session: Session, entry_id: int, key: str) -> FactStatement | None:
    return session.scalar(
        sa.select(FactStatement).where(FactStatement.entry_id == entry_id, FactStatement.key == key)
    )


def _statement_technologies(text: str, extra: list[str] | None = None) -> list[str]:
    return _unique([*(extra or []), *find_skills(text)])


def _entry_technologies(item: SuggestedEntry) -> list[str]:
    text = " ".join([item.title, item.organization or ""])
    return _unique([*_known_skills(item.technologies), *find_skills(text)])


def _known_skills(names: list[str]) -> list[str]:
    """Only canonical skill names, deduplicated, in order (importer data is untrusted)."""
    return _unique([name for name in (n.strip() for n in names) if name in SKILLS])


def _http_url(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip()
    try:
        parts = urlsplit(value)
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or not parts.netloc or len(value) > 2048:
        return None
    return value


def _cut(value: str | None, limit: int) -> str | None:
    value = _blank_to_none(value)
    return value[:limit] if value else None


def add_suggestions(
    session: Session, profile: UserProfile, items: list[SuggestedEntry]
) -> ImportReport:
    """Store importer output as suggestions. Existing facts (of any status) are left alone."""
    entries_added = statements_added = skipped = 0
    for item in items:
        title = clean_text(item.title)[:200]
        if not title:
            skipped += 1
            continue
        organization = _cut(item.organization, 200)
        key = entry_key(item.kind, title, organization)
        entry = _find_entry(session, profile.id, key)
        if entry is None:
            entry = FactEntry(
                profile_id=profile.id,
                kind=item.kind,
                title=title,
                organization=organization,
                location=_cut(item.location, 120),
                dates_text=_cut(item.dates_text, 80),
                url=_http_url(item.url),
                technologies=_entry_technologies(item),
                source=item.source,
                source_ref=_cut(item.source_ref, 2048),
                status=FactStatus.SUGGESTED,
                edited=False,
                sort_order=_next_order(session, FactEntry, FactEntry.profile_id, profile.id),
                key=key,
                is_demo=profile.is_demo,
            )
            session.add(entry)
            session.flush()
            entries_added += 1
        else:
            skipped += 1
        for statement in item.statements:
            text = clean_text(statement.text)
            if not text:
                skipped += 1
                continue
            text = text[:MAX_STATEMENT]
            skey = statement_key(text)
            if entry.status == FactStatus.REJECTED or _find_statement(session, entry.id, skey):
                skipped += 1
                continue
            excerpt = _blank_to_none(statement.source_excerpt)
            session.add(
                FactStatement(
                    entry_id=entry.id,
                    text=text,
                    technologies=_statement_technologies(text),
                    source=item.source,
                    source_ref=_cut(item.source_ref, 2048),
                    source_excerpt=excerpt[:500] if excerpt else None,
                    status=FactStatus.SUGGESTED,
                    edited=False,
                    sort_order=_next_order(
                        session, FactStatement, FactStatement.entry_id, entry.id
                    ),
                    key=skey,
                    is_demo=entry.is_demo,
                )
            )
            session.flush()
            statements_added += 1
    session.commit()
    return ImportReport(entries_added, statements_added, skipped)


def get_entry(session: Session, profile_id: int, entry_id: int) -> FactEntry:
    entry = session.get(FactEntry, entry_id)
    if entry is None or entry.profile_id != profile_id:
        raise FactNotFoundError("Entry not found.")
    return entry


def get_statement(session: Session, profile_id: int, statement_id: int) -> FactStatement:
    statement = session.get(FactStatement, statement_id)
    if statement is None or statement.entry.profile_id != profile_id:
        raise FactNotFoundError("Statement not found.")
    return statement


def _refuse_existing(found: FactEntry | FactStatement | None, what: str) -> None:
    if found is None:
        return
    if found.status == FactStatus.REJECTED:
        raise FactError(f"This {what} was rejected earlier. Restore it from 'Show rejected'.")
    raise FactError(f"This {what} already exists.")


def add_entry(session: Session, profile: UserProfile, data: EntryIn) -> FactEntry:
    organization = _blank_to_none(data.organization)
    key = entry_key(data.kind, data.title, organization)
    _refuse_existing(_find_entry(session, profile.id, key), "entry")
    probe = SuggestedEntry(
        kind=data.kind,
        title=data.title,
        source=FactSource.MANUAL,
        source_ref=None,
        organization=organization,
        technologies=data.technologies or [],
    )
    entry = FactEntry(
        profile_id=profile.id,
        kind=data.kind,
        title=clean_text(data.title),
        organization=organization,
        location=_blank_to_none(data.location),
        dates_text=_blank_to_none(data.dates_text),
        url=data.url,
        technologies=_entry_technologies(probe),
        source=FactSource.MANUAL,
        source_ref=None,
        status=FactStatus.APPROVED,
        edited=False,
        sort_order=_next_order(session, FactEntry, FactEntry.profile_id, profile.id),
        key=key,
        is_demo=profile.is_demo,
    )
    session.add(entry)
    session.commit()
    return entry


def update_entry(session: Session, entry: FactEntry, data: EntryUpdate) -> FactEntry:
    changes = {name: getattr(data, name) for name in data.model_fields_set}
    kind = changes.get("kind") or entry.kind
    title = clean_text(changes["title"]) if changes.get("title") else entry.title
    organization = (
        _blank_to_none(changes["organization"]) if "organization" in changes else entry.organization
    )
    # The key stays as first created: it is the identity used to dedupe re-imports.
    entry.kind, entry.title, entry.organization = kind, title, organization
    if "location" in changes:
        entry.location = _blank_to_none(changes["location"])
    if "dates_text" in changes:
        entry.dates_text = _blank_to_none(changes["dates_text"])
    if "url" in changes:
        entry.url = changes["url"]
    if changes.get("technologies") is not None:
        entry.technologies = _unique(changes["technologies"])
    if changes.get("sort_order") is not None:
        entry.sort_order = changes["sort_order"]
    entry.edited = True
    session.commit()
    return entry


def add_statement(session: Session, entry: FactEntry, data: StatementIn) -> FactStatement:
    text = clean_text(data.text)
    if not text:
        raise FactError("The statement is empty.")
    key = statement_key(text)
    _refuse_existing(_find_statement(session, entry.id, key), "statement")
    statement = FactStatement(
        entry_id=entry.id,
        text=text,
        technologies=_statement_technologies(text, data.technologies),
        source=FactSource.MANUAL,
        source_ref=None,
        source_excerpt=None,
        status=FactStatus.APPROVED,
        edited=False,
        sort_order=_next_order(session, FactStatement, FactStatement.entry_id, entry.id),
        key=key,
        is_demo=entry.is_demo,
    )
    session.add(statement)
    session.commit()
    return statement


def update_statement(
    session: Session, statement: FactStatement, data: StatementUpdate
) -> FactStatement:
    changes = {name: getattr(data, name) for name in data.model_fields_set}
    if changes.get("text") is not None:
        text = clean_text(changes["text"])
        if not text:
            raise FactError("The statement is empty.")
        statement.text = text
        if changes.get("technologies") is None:
            statement.technologies = _statement_technologies(text)
    if changes.get("technologies") is not None:
        statement.technologies = _unique(changes["technologies"])
    if changes.get("sort_order") is not None:
        statement.sort_order = changes["sort_order"]
    statement.edited = True
    session.commit()
    return statement


def set_status(session: Session, fact: FactEntry | FactStatement, status: FactStatus) -> None:
    fact.status = status
    session.commit()


def delete_fact(session: Session, fact: FactEntry | FactStatement) -> None:
    session.delete(fact)
    session.commit()


def approved_entries(session: Session, profile_id: int, *, demo: bool) -> dict[int, FactEntry]:
    """Approved entries of the profile, demo or real only (a résumé never mixes the two)."""
    rows = session.scalars(
        sa.select(FactEntry)
        .where(
            FactEntry.profile_id == profile_id,
            FactEntry.status == FactStatus.APPROVED,
            FactEntry.is_demo.is_(demo),
        )
        .order_by(FactEntry.sort_order, FactEntry.id)
    )
    return {row.id: row for row in rows}


def approved_statements(session: Session, profile_id: int, *, demo: bool) -> list[FactStatement]:
    """Approved statements of approved entries; `demo` picks the demo or the real entries."""
    return list(
        session.scalars(
            sa.select(FactStatement)
            .join(FactEntry, FactStatement.entry_id == FactEntry.id)
            .where(
                FactEntry.profile_id == profile_id,
                FactEntry.status == FactStatus.APPROVED,
                FactEntry.is_demo.is_(demo),
                FactStatement.status == FactStatus.APPROVED,
            )
            .options(selectinload(FactStatement.entry))
            .order_by(
                FactEntry.sort_order, FactEntry.id, FactStatement.sort_order, FactStatement.id
            )
        )
    )


def approved_skills(session: Session, profile: UserProfile, *, demo: bool) -> set[str]:
    """Profile skills plus the technologies of approved facts (demo or real ones only)."""
    skills = {skill.casefold() for skill in profile.skills or []}
    for entry in approved_entries(session, profile.id, demo=demo).values():
        skills.update(tech.casefold() for tech in entry.technologies or [])
    for statement in approved_statements(session, profile.id, demo=demo):
        skills.update(tech.casefold() for tech in statement.technologies or [])
    return skills
