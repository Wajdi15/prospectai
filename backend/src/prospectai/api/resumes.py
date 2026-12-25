"""Résumé template upload and check, and the résumé build settings."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Query, Response, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from prospectai.api.deps import HttpDep, PathsDep, RobotsDep, SessionDep
from prospectai.db.base import utcnow
from prospectai.db.enums import ResearchMode, ResumeLanguage, ResumeStatus
from prospectai.db.models import PostingSnapshot, Prospect, Resume
from prospectai.paths import AppPaths
from prospectai.schemas.resume import (
    ResumeContent,
    ResumeOut,
    ResumeOutputs,
    ResumeRunCreate,
    ResumeSelection,
    ResumeSnapshotOut,
    ResumeUpdate,
)
from prospectai.services import preferences as prefs_service
from prospectai.services.direct import organization_label
from prospectai.services.resume import build as build_service
from prospectai.services.resume import resumes as service
from prospectai.services.resume import template as tpl
from prospectai.services.resume.build import find_engine
from prospectai.services.resume.postings import PostingError
from prospectai.services.resume.review import create_review_run
from prospectai.services.resume.writer import create_writer_run

router = APIRouter(prefix="/api/resume", tags=["resume"])
resumes_router = APIRouter(prefix="/api", tags=["resume"])
CHUNK_SIZE = 64 * 1024
SectionTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class TemplateInfoOut(BaseModel):
    files: list[str]
    main: str
    uploaded_at: datetime


class TemplateProblemOut(BaseModel):
    line: int | None
    message: str


class TemplateCheckOut(BaseModel):
    ok: bool
    blocks: list[str]
    problems: list[TemplateProblemOut]


class TemplateUploadOut(BaseModel):
    template: TemplateInfoOut
    check: TemplateCheckOut


class SnippetOut(BaseModel):
    snippet: str


class ResumeSettingsOut(BaseModel):
    engine: Literal["pdflatex", "xelatex", "lualatex"]
    engine_path: str | None
    engine_found: bool
    page_limit: int
    section_titles: dict[str, dict[str, str]]


class ResumeSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    engine: Literal["pdflatex", "xelatex", "lualatex"]
    engine_path: str | None = None
    page_limit: int = Field(ge=1, le=3)
    section_titles: dict[str, dict[str, SectionTitle]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self) -> ResumeSettingsIn:
        languages = {language.value for language in ResumeLanguage}
        for language, titles in self.section_titles.items():
            if language not in languages:
                raise ValueError(f"Unknown language: {language}")
            for block in titles:
                if block not in tpl.TEMPLATE_BLOCKS:
                    raise ValueError(f"Unknown block: {block}")
        path = (self.engine_path or "").strip()
        self.engine_path = path or None
        if path:
            candidate = Path(path)
            if not candidate.is_absolute() or not candidate.is_file():
                raise ValueError("The engine path must be an absolute path to an existing file.")
            if candidate.stem.lower() != self.engine:
                raise ValueError(f"The file name must be {self.engine} (the chosen engine).")
        return self


def _info_out(info: tpl.TemplateInfo) -> TemplateInfoOut:
    return TemplateInfoOut(files=info.files, main=info.main, uploaded_at=info.uploaded_at)


def _check_out(check: tpl.TemplateCheck) -> TemplateCheckOut:
    return TemplateCheckOut(
        ok=check.ok,
        blocks=check.blocks,
        problems=[TemplateProblemOut(line=p.line, message=p.message) for p in check.problems],
    )


def _file_limit(name: str) -> int:
    if Path(name).suffix.lower() in tpl.IMAGE_EXTENSIONS:
        return tpl.MAX_IMAGE_BYTES
    return tpl.MAX_TEXT_BYTES


@router.put("/template", response_model=TemplateUploadOut)
def upload_template(files: list[UploadFile], paths: PathsDep) -> TemplateUploadOut:
    # A plain `def` endpoint runs in a worker thread. Read in chunks and stop at the first limit.
    if len(files) > tpl.MAX_FILES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"At most {tpl.MAX_FILES} files are allowed."
        )
    collected: list[tuple[str, bytes]] = []
    total = 0
    for upload in files:
        name = upload.filename or ""
        limit = _file_limit(name)
        data = bytearray()
        while chunk := upload.file.read(CHUNK_SIZE):
            data.extend(chunk)
            total += len(chunk)
            if len(data) > limit:
                raise HTTPException(
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    f"{name} is larger than {limit // 1024} KB.",
                )
            if total > tpl.MAX_TOTAL_BYTES:
                raise HTTPException(
                    status.HTTP_413_CONTENT_TOO_LARGE, "The files together may be at most 5 MB."
                )
        collected.append((name, bytes(data)))
    try:
        info = tpl.store_template(paths, collected)
    except tpl.TemplateError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return TemplateUploadOut(template=_info_out(info), check=_check_out(tpl.check_template(paths)))


@router.get("/template", response_model=TemplateInfoOut | None)
def get_template(paths: PathsDep) -> TemplateInfoOut | None:
    info = tpl.template_info(paths)
    return _info_out(info) if info else None


@router.delete("/template", status_code=status.HTTP_204_NO_CONTENT)
def delete_template(paths: PathsDep) -> None:
    tpl.delete_template(paths)


@router.get("/template/check", response_model=TemplateCheckOut)
def check_template(paths: PathsDep) -> TemplateCheckOut:
    return _check_out(tpl.check_template(paths))


@router.get("/template/snippet", response_model=SnippetOut)
def snippet() -> SnippetOut:
    return SnippetOut(snippet=tpl.STARTER_SNIPPET)


def _settings_out(paths: PathsDep) -> ResumeSettingsOut:
    resume = prefs_service.load_preferences(paths).resume
    return ResumeSettingsOut(
        engine=resume.engine,
        engine_path=resume.engine_path,
        engine_found=find_engine(resume) is not None,
        page_limit=resume.page_limit,
        section_titles={
            language.value: dict(titles) for language, titles in resume.section_titles.items()
        },
    )


@router.get("/settings", response_model=ResumeSettingsOut)
def get_settings(paths: PathsDep) -> ResumeSettingsOut:
    return _settings_out(paths)


@router.put("/settings", response_model=ResumeSettingsOut)
def put_settings(data: ResumeSettingsIn, paths: PathsDep) -> ResumeSettingsOut:
    preferences = prefs_service.load_preferences(paths)
    titles = {
        language: dict(values) for language, values in preferences.resume.section_titles.items()
    }
    for language, values in data.section_titles.items():
        titles[ResumeLanguage(language)].update(values)
    preferences.resume = prefs_service.ResumePreferences(
        engine=data.engine,
        engine_path=data.engine_path,
        page_limit=data.page_limit,
        section_titles=titles,
    )
    prefs_service.save_preferences(paths, preferences)
    return _settings_out(paths)


# --- résumés --------------------------------------------------------------------------------

DOWNLOADS = {
    "resume.tex": "text/x-tex",
    "resume.pdf": "application/pdf",
    "resume.zip": "application/zip",
}


def _error(exc: Exception) -> HTTPException:
    if isinstance(exc, service.ResumeNotFoundError):
        return HTTPException(status.HTTP_404_NOT_FOUND, str(exc))
    if isinstance(exc, tpl.TemplateError):
        return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))
    return HTTPException(status.HTTP_409_CONFLICT, str(exc))


def _out(session: SessionDep, paths: AppPaths, resume: Resume) -> ResumeOut:
    prospect = session.get(Prospect, resume.prospect_id)
    opportunity = prospect.opportunity if prospect else None
    organization = prospect.organization if prospect else None
    snapshot = session.get(PostingSnapshot, resume.snapshot_id)
    selection = resume.selection or {}
    return ResumeOut(
        id=resume.id,
        prospect_id=resume.prospect_id,
        kind=prospect.kind if prospect else None,
        title=opportunity.title if opportunity else "",
        organization=organization_label(organization) if organization else None,
        version=resume.version,
        language=resume.language,
        status=resume.status,
        snapshot=ResumeSnapshotOut(
            method=snapshot.method,
            fetched_at=snapshot.fetched_at,
            needs_confirmation=service.needs_confirmation(prospect, snapshot),
        )
        if snapshot
        else None,
        requirements=list(resume.requirements or []),
        selection=ResumeSelection(
            entry_ids=selection.get("entry_ids", []),
            statement_ids=selection.get("statement_ids", []),
        ),
        content=ResumeContent.model_validate(resume.content) if resume.content else None,
        flags=list(resume.flags or []),
        review=resume.review,
        writer_run_id=resume.writer_run_id,
        reviewer_run_id=resume.reviewer_run_id,
        pdf_pages=resume.pdf_pages,
        prepared_at=resume.prepared_at,
        is_demo=resume.is_demo,
        outputs=ResumeOutputs(**service.resume_outputs(paths, resume)),
    )


@resumes_router.post(
    "/prospects/{prospect_id}/resumes",
    response_model=ResumeOut,
    status_code=status.HTTP_201_CREATED,
)
def start_resume(
    prospect_id: int, session: SessionDep, paths: PathsDep, http: HttpDep, robots: RobotsDep
) -> ResumeOut:
    try:
        resume = service.start_resume(session, paths, http, robots, prospect_id, now=utcnow())
    except (service.ResumeError, PostingError) as exc:
        session.rollback()
        raise _error(exc) from exc
    return _out(session, paths, resume)


@resumes_router.get("/resumes", response_model=list[ResumeOut])
def list_resumes(
    session: SessionDep,
    paths: PathsDep,
    prospect_id: int | None = None,
    status_: Annotated[ResumeStatus | None, Query(alias="status")] = None,
) -> list[ResumeOut]:
    query = sa.select(Resume).order_by(Resume.created_at.desc(), Resume.id.desc()).limit(500)
    if prospect_id is not None:
        query = query.where(Resume.prospect_id == prospect_id)
    if status_ is not None:
        query = query.where(Resume.status == status_)
    return [_out(session, paths, resume) for resume in session.scalars(query)]


@resumes_router.get("/resumes/{resume_id}", response_model=ResumeOut)
def get_resume(resume_id: int, session: SessionDep, paths: PathsDep) -> ResumeOut:
    try:
        return _out(session, paths, service.get_resume(session, resume_id))
    except service.ResumeError as exc:
        raise _error(exc) from exc


@resumes_router.patch("/resumes/{resume_id}", response_model=ResumeOut)
def update_resume(
    resume_id: int, body: ResumeUpdate, session: SessionDep, paths: PathsDep
) -> ResumeOut:
    try:
        resume = service.get_resume(session, resume_id)
        return _out(session, paths, service.update_resume(session, resume, body, now=utcnow()))
    except (service.ResumeError, PostingError) as exc:
        session.rollback()
        raise _error(exc) from exc


@resumes_router.post("/resumes/{resume_id}/write", status_code=status.HTTP_201_CREATED)
def write_resume(
    resume_id: int, body: ResumeRunCreate, session: SessionDep, paths: PathsDep
) -> dict[str, int]:
    """Create a Résumé Writer run. The content appears when its result is imported."""
    try:
        resume = service.get_resume(session, resume_id)
        run = create_writer_run(session, paths, resume, ResearchMode(body.mode))
    except (service.ResumeError, tpl.TemplateError) as exc:
        session.rollback()
        raise _error(exc) from exc
    return {"run_id": run.id}


@resumes_router.post("/resumes/{resume_id}/review", status_code=status.HTTP_201_CREATED)
def review_resume(
    resume_id: int, body: ResumeRunCreate, session: SessionDep, paths: PathsDep
) -> dict[str, int]:
    """Create a Résumé Reviewer run. The verdicts appear when its result is imported."""
    try:
        resume = service.get_resume(session, resume_id)
        run = create_review_run(session, paths, resume, ResearchMode(body.mode))
    except (service.ResumeError, tpl.TemplateError) as exc:
        session.rollback()
        raise _error(exc) from exc
    return {"run_id": run.id}


@resumes_router.post("/resumes/{resume_id}/approve", response_model=ResumeOut)
def approve_resume(resume_id: int, session: SessionDep, paths: PathsDep) -> ResumeOut:
    try:
        resume = service.get_resume(session, resume_id)
        return _out(session, paths, service.approve_resume(session, resume, paths=paths))
    except service.ResumeError as exc:
        session.rollback()
        raise _error(exc) from exc


@resumes_router.post("/resumes/{resume_id}/build", response_model=ResumeOut)
def build_resume(resume_id: int, session: SessionDep, paths: PathsDep) -> ResumeOut:
    try:
        resume = service.get_resume(session, resume_id)
        prefs = prefs_service.load_preferences(paths).resume
        return _out(session, paths, service.build_resume(session, paths, prefs, resume))
    except (service.ResumeError, tpl.TemplateError) as exc:
        session.rollback()
        raise _error(exc) from exc


@resumes_router.post("/resumes/{resume_id}/discard", response_model=ResumeOut)
def discard_resume(resume_id: int, session: SessionDep, paths: PathsDep) -> ResumeOut:
    try:
        resume = service.get_resume(session, resume_id)
        return _out(session, paths, service.discard_resume(session, resume))
    except service.ResumeError as exc:
        session.rollback()
        raise _error(exc) from exc


@resumes_router.get("/resumes/{resume_id}/{name}")
def download(resume_id: int, name: str, session: SessionDep, paths: PathsDep) -> Response:
    media_type = DOWNLOADS.get(name)
    if media_type is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    try:
        resume = service.get_resume(session, resume_id)
    except service.ResumeError as exc:
        raise _error(exc) from exc
    if name == "resume.pdf" and resume.status != ResumeStatus.PREPARED:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The PDF is offered only for a prepared résumé. Build the résumé first.",
        )
    try:
        if name == "resume.zip":
            content = build_service.zip_sources(paths, resume.id)
        else:
            content = (paths.resume_output_dir / str(resume.id) / name).read_bytes()
    except FileNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"There is no {name} yet.") from exc
    filename = f"prospectai-resume-{resume.id}-v{resume.version}.{name.rsplit('.', 1)[1]}"
    return Response(
        content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )
