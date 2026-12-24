"""Outreach drafts. Nothing here sends anything: the user copies or downloads a draft."""

from __future__ import annotations

from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Query, Response, status

from prospectai.api.deps import HttpDep, PathsDep, RobotsDep, SessionDep
from prospectai.db.enums import DIRECT_KINDS, DraftStatus, ResearchMode
from prospectai.db.models import Campaign, ContactChannel, Draft, Prospect
from prospectai.schemas.drafts import (
    DraftApprove,
    DraftCreate,
    DraftExport,
    DraftOut,
    DraftRunCreate,
    DraftSent,
    DraftUpdate,
    ResumeChoiceOut,
)
from prospectai.services import drafts as service
from prospectai.services.direct import organization_label
from prospectai.services.draft_attachments import attachment_problem, can_attach, resume_choices
from prospectai.services.draft_tasks import create_draft_run
from prospectai.services.preferences import load_preferences
from prospectai.services.profile_service import ProfileService

router = APIRouter(prefix="/api/drafts", tags=["drafts"])


def _error(exc: service.DraftError) -> HTTPException:
    if isinstance(exc, service.DraftNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    return HTTPException(status.HTTP_409_CONFLICT, str(exc))


def _out(session: SessionDep, draft: Draft, paths: PathsDep | None = None) -> DraftOut:
    """One draft. Lists leave out `paths`: what the page of a draft says about its résumés needs
    the facts and the files."""
    prospect = session.get(Prospect, draft.prospect_id)
    if prospect is None:  # pragma: no cover - drafts are deleted with their prospect
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prospect not found.")
    campaign = session.get(Campaign, prospect.campaign_id)
    channel = session.get(ContactChannel, draft.contact_channel_id or -1)
    opportunity = prospect.opportunity
    organization = prospect.organization
    profile = ProfileService(session).get()
    choices, problem, to_add = [], None, None
    if paths is not None and prospect.kind in DIRECT_KINDS:
        choices = [
            ResumeChoiceOut(id=resume.id, version=resume.version, language=resume.language)
            for resume in resume_choices(session, paths, prospect.id)
        ]
        if can_attach(prospect, draft.recipient):
            problem = attachment_problem(session, paths, draft)
        else:
            choices, to_add = [], next(iter(choices), None)
    return DraftOut(
        id=draft.id,
        prospect_id=prospect.id,
        prospect_kind=prospect.kind,
        prospect_title=opportunity.title
        if opportunity
        else (organization_label(organization) if organization else ""),
        organization_name=organization_label(organization) if organization else None,
        campaign_id=prospect.campaign_id,
        campaign_name=campaign.name if campaign else "",
        contact_channel_id=draft.contact_channel_id,
        research_run_id=draft.research_run_id,
        origin=draft.origin,
        purpose=draft.purpose,
        recipient=draft.recipient,
        recipient_name=draft.recipient_name,
        subject=draft.subject,
        body=draft.body,
        closing=service.closing_block(draft, profile, channel.source_url if channel else None),
        resume_id=draft.resume_id,
        resume_choices=choices,
        resume_problem=problem,
        pdf_to_add=to_add,
        status=draft.status,
        language=draft.language,
        evidence_ids=draft.evidence_ids or [],
        requirements=draft.requirements or [],
        warnings=draft.warnings or [],
        created_at=draft.created_at,
        updated_at=draft.updated_at,
        approved_at=draft.approved_at,
        exported_at=draft.exported_at,
        sent_at=draft.sent_at,
        is_demo=draft.is_demo,
    )


@router.get("", response_model=list[DraftOut])
def list_drafts(
    session: SessionDep,
    prospect_id: int | None = None,
    draft_status: Annotated[list[DraftStatus] | None, Query(alias="status")] = None,
    sent: bool | None = None,
    include_demo: bool = False,
) -> list[DraftOut]:
    query = sa.select(Draft).order_by(Draft.updated_at.desc(), Draft.id.desc()).limit(500)
    if prospect_id is not None:
        query = query.where(Draft.prospect_id == prospect_id)
    if draft_status:
        query = query.where(Draft.status.in_(draft_status))
    if sent is not None:
        query = query.where(Draft.sent_at.is_not(None) if sent else Draft.sent_at.is_(None))
    if not include_demo and prospect_id is None:
        query = query.where(Draft.is_demo.is_(False))
    return [_out(session, draft) for draft in session.scalars(query)]


@router.post("", response_model=DraftOut, status_code=status.HTTP_201_CREATED)
def create_draft(body: DraftCreate, session: SessionDep, paths: PathsDep) -> DraftOut:
    try:
        draft = service.create_template_draft(
            session, paths, load_preferences(paths).outreach, body.prospect_id, body.channel_id
        )
    except service.DraftError as exc:
        session.rollback()
        raise _error(exc) from exc
    return _out(session, draft, paths)


@router.post("/claude", status_code=status.HTTP_201_CREATED)
def create_claude_draft(
    body: DraftRunCreate, session: SessionDep, paths: PathsDep, http: HttpDep, robots: RobotsDep
) -> dict[str, int]:
    """Create an Email Writer run. The draft appears when its result is imported.

    The first one for a startup or professor reads a few pages of theirs.
    """
    try:
        run = create_draft_run(
            session,
            paths,
            load_preferences(paths).outreach,
            body.prospect_id,
            body.channel_id,
            ResearchMode(body.mode),
            http=http,
            robots=robots,
        )
    except service.DraftError as exc:
        session.rollback()
        raise _error(exc) from exc
    return {"run_id": run.id}


@router.get("/{draft_id}", response_model=DraftOut)
def get_draft(draft_id: int, session: SessionDep, paths: PathsDep) -> DraftOut:
    try:
        return _out(session, service.get_draft(session, draft_id), paths)
    except service.DraftError as exc:
        raise _error(exc) from exc


@router.patch("/{draft_id}", response_model=DraftOut)
def update_draft(
    draft_id: int, body: DraftUpdate, session: SessionDep, paths: PathsDep
) -> DraftOut:
    try:
        draft = service.get_draft(session, draft_id)
        resume_id = body.resume_id if "resume_id" in body.model_fields_set else service.UNSET
        draft = service.update_draft(
            session, paths, draft, body.updated_at, body.subject, body.body, resume_id
        )
        return _out(session, draft, paths)
    except service.DraftError as exc:
        session.rollback()
        raise _error(exc) from exc


@router.post("/{draft_id}/approve", response_model=DraftOut)
def approve_draft(
    draft_id: int, body: DraftApprove, session: SessionDep, paths: PathsDep
) -> DraftOut:
    try:
        draft = service.get_draft(session, draft_id)
        outreach = load_preferences(paths).outreach
        draft = service.approve_draft(
            session, paths, outreach, draft, body.updated_at, body.confirm_warnings
        )
        return _out(session, draft, paths)
    except service.DraftError as exc:
        session.rollback()
        raise _error(exc) from exc


def _export(draft_id: int, session: SessionDep, paths: PathsDep) -> service.ExportedDraft:
    try:
        draft = service.get_draft(session, draft_id)
        return service.export_draft(session, paths, load_preferences(paths).outreach, draft)
    except service.DraftError as exc:
        session.rollback()
        raise _error(exc) from exc


@router.post("/{draft_id}/export", response_model=DraftExport)
def export_text(draft_id: int, session: SessionDep, paths: PathsDep) -> DraftExport:
    exported = _export(draft_id, session, paths)
    return DraftExport(
        recipient=exported.recipient,
        subject=exported.subject,
        text=exported.text,
        is_email=exported.is_email,
    )


@router.post("/{draft_id}/export.eml")
def export_eml(draft_id: int, session: SessionDep, paths: PathsDep) -> Response:
    exported = _export(draft_id, session, paths)
    if not exported.is_email:
        raise HTTPException(
            status.HTTP_409_CONFLICT, "This draft is for an application page: copy it instead."
        )
    try:
        content = service.to_eml(
            exported.recipient, exported.subject, exported.text, exported.attachment
        )
    except service.DraftError as exc:
        raise _error(exc) from exc
    return Response(
        content,
        media_type="message/rfc822",
        headers={
            "Content-Disposition": f'attachment; filename="prospectai-draft-{draft_id}.eml"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/{draft_id}/sent", response_model=DraftOut)
def mark_sent(draft_id: int, body: DraftSent, session: SessionDep, paths: PathsDep) -> DraftOut:
    try:
        draft = service.get_draft(session, draft_id)
        outreach = load_preferences(paths).outreach
        draft = service.mark_sent(session, outreach, draft, body.sent_at)
        return _out(session, draft, paths)
    except service.DraftError as exc:
        session.rollback()
        raise _error(exc) from exc


@router.post("/{draft_id}/discard", response_model=DraftOut)
def discard_draft(draft_id: int, session: SessionDep, paths: PathsDep) -> DraftOut:
    try:
        draft = service.get_draft(session, draft_id)
        return _out(session, service.discard_draft(session, draft), paths)
    except service.DraftError as exc:
        session.rollback()
        raise _error(exc) from exc
