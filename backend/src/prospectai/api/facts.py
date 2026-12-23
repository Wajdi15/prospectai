"""The fact bank: entries and statements, and the importers that suggest new ones."""

from __future__ import annotations

from typing import Literal

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Response, status

from prospectai.api.deps import HttpDep, SessionDep
from prospectai.db.enums import FactStatus
from prospectai.db.models import FactEntry, UserProfile
from prospectai.schemas.facts import (
    AllowanceOut,
    EntryIn,
    EntryUpdate,
    FactEntryOut,
    FactStatementOut,
    GithubImportIn,
    GithubListIn,
    GithubListOut,
    GithubRepoOut,
    ImportOut,
    PortfolioImportIn,
    StatementIn,
    StatementUpdate,
)
from prospectai.services.profile_service import ProfileService
from prospectai.services.resume import facts as service
from prospectai.services.resume import import_github, import_portfolio
from prospectai.services.resume.import_cv import split_cv

router = APIRouter(prefix="/api/facts", tags=["facts"])


def _error(exc: service.FactError | import_github.GithubError) -> HTTPException:
    if isinstance(exc, service.FactNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))


def _limit(exc: import_github.GithubLimitError) -> HTTPException:
    when = f" Try again after {exc.reset_at.isoformat()}." if exc.reset_at else ""
    return HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS, f"GitHub's hourly allowance is used up.{when}"
    )


def _profile(session: SessionDep) -> UserProfile:
    profile = ProfileService(session).get()
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No profile yet. Start onboarding.")
    return profile


def _entry_out(entry: FactEntry) -> FactEntryOut:
    out = FactEntryOut.model_validate(entry)
    out.statements.sort(key=lambda s: (s.sort_order, s.id))
    return out


@router.get("", response_model=list[FactEntryOut])
def list_facts(session: SessionDep) -> list[FactEntryOut]:
    profile = _profile(session)
    entries = session.scalars(
        sa.select(FactEntry)
        .where(FactEntry.profile_id == profile.id)
        .order_by(FactEntry.kind, FactEntry.sort_order, FactEntry.id)
    ).all()
    return [_entry_out(entry) for entry in entries]


@router.post("/entries", response_model=FactEntryOut, status_code=status.HTTP_201_CREATED)
def create_entry(body: EntryIn, session: SessionDep) -> FactEntryOut:
    profile = _profile(session)
    try:
        return _entry_out(service.add_entry(session, profile, body))
    except service.FactError as exc:
        raise _error(exc) from exc


@router.patch("/entries/{entry_id}", response_model=FactEntryOut)
def update_entry(entry_id: int, body: EntryUpdate, session: SessionDep) -> FactEntryOut:
    profile = _profile(session)
    try:
        entry = service.get_entry(session, profile.id, entry_id)
        return _entry_out(service.update_entry(session, entry, body))
    except service.FactError as exc:
        raise _error(exc) from exc


@router.delete("/entries/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_entry(entry_id: int, session: SessionDep) -> Response:
    profile = _profile(session)
    try:
        service.delete_fact(session, service.get_entry(session, profile.id, entry_id))
    except service.FactError as exc:
        raise _error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post(
    "/entries/{entry_id}/statements",
    response_model=FactStatementOut,
    status_code=status.HTTP_201_CREATED,
)
def create_statement(entry_id: int, body: StatementIn, session: SessionDep) -> FactStatementOut:
    profile = _profile(session)
    try:
        entry = service.get_entry(session, profile.id, entry_id)
        return FactStatementOut.model_validate(service.add_statement(session, entry, body))
    except service.FactError as exc:
        raise _error(exc) from exc


@router.patch("/statements/{statement_id}", response_model=FactStatementOut)
def update_statement(
    statement_id: int, body: StatementUpdate, session: SessionDep
) -> FactStatementOut:
    profile = _profile(session)
    try:
        statement = service.get_statement(session, profile.id, statement_id)
        return FactStatementOut.model_validate(service.update_statement(session, statement, body))
    except service.FactError as exc:
        raise _error(exc) from exc


@router.delete("/statements/{statement_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_statement(statement_id: int, session: SessionDep) -> Response:
    profile = _profile(session)
    try:
        service.delete_fact(session, service.get_statement(session, profile.id, statement_id))
    except service.FactError as exc:
        raise _error(exc) from exc
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _decide(
    kind: Literal["entries", "statements"], fact_id: int, session: SessionDep, new: FactStatus
) -> FactEntryOut | FactStatementOut:
    profile = _profile(session)
    try:
        if kind == "entries":
            entry = service.get_entry(session, profile.id, fact_id)
            service.set_status(session, entry, new)
            return _entry_out(entry)
        statement = service.get_statement(session, profile.id, fact_id)
        service.set_status(session, statement, new)
        return FactStatementOut.model_validate(statement)
    except service.FactError as exc:
        raise _error(exc) from exc


@router.post("/{kind}/{fact_id}/approve", response_model=FactEntryOut | FactStatementOut)
def approve(kind: Literal["entries", "statements"], fact_id: int, session: SessionDep):
    return _decide(kind, fact_id, session, FactStatus.APPROVED)


@router.post("/{kind}/{fact_id}/reject", response_model=FactEntryOut | FactStatementOut)
def reject(kind: Literal["entries", "statements"], fact_id: int, session: SessionDep):
    return _decide(kind, fact_id, session, FactStatus.REJECTED)


def _report(report: service.ImportReport, **extra) -> ImportOut:
    return ImportOut(
        entries_added=report.entries_added,
        statements_added=report.statements_added,
        skipped=report.skipped,
        **extra,
    )


@router.post("/import/cv", response_model=ImportOut)
def import_cv(session: SessionDep) -> ImportOut:
    profile = _profile(session)
    if not profile.cv_text:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Upload a CV first.")
    return _report(service.add_suggestions(session, profile, split_cv(profile.cv_text)))


@router.post("/import/github/list", response_model=GithubListOut)
def list_github(body: GithubListIn, http: HttpDep) -> GithubListOut:
    try:
        repos, allowance = import_github.list_repositories(http, body.username)
    except import_github.GithubLimitError as exc:
        raise _limit(exc) from exc
    except import_github.GithubError as exc:
        raise _error(exc) from exc
    return GithubListOut(
        repos=[GithubRepoOut.model_validate(r, from_attributes=True) for r in repos],
        allowance=AllowanceOut(remaining=allowance.remaining, reset_at=allowance.reset_at),
    )


@router.post("/import/github", response_model=ImportOut)
def import_github_repos(body: GithubImportIn, session: SessionDep, http: HttpDep) -> ImportOut:
    profile = _profile(session)
    try:
        entries, _allowance = import_github.import_repositories(http, body.username, body.repos)
    except import_github.GithubLimitError as exc:
        report = service.add_suggestions(session, profile, exc.entries)
        return _report(report, stopped_at_limit=True, reset_at=exc.reset_at)
    except import_github.GithubError as exc:
        raise _error(exc) from exc
    return _report(service.add_suggestions(session, profile, entries))


@router.post("/import/portfolio", response_model=ImportOut)
def import_portfolio_text(body: PortfolioImportIn, session: SessionDep) -> ImportOut:
    profile = _profile(session)
    try:
        entries = import_portfolio.split_portfolio(body.text, body.url)
    except service.FactError as exc:
        raise _error(exc) from exc
    return _report(service.add_suggestions(session, profile, entries))
