"""Research runs: task generation, result import, Claude Code runs and the demo."""

from __future__ import annotations

from typing import Annotated

import sqlalchemy as sa
from fastapi import APIRouter, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from prospectai.agents import AGENTS
from prospectai.api.deps import PathsDep, SessionDep
from prospectai.db.enums import ResearchAgent, ResearchMode, ResearchRunStatus
from prospectai.db.models import Campaign, Draft, ResearchRun, Resume
from prospectai.schemas.research import AGENT_KIND
from prospectai.schemas.research_api import (
    AgentOut,
    FolderImportOut,
    ImportIn,
    ImportOut,
    PositionOut,
    PromptOut,
    RunCreate,
    RunOut,
    SummaryOut,
)
from prospectai.services import demo, prospect_queries
from prospectai.services.claude_runner import ClaudeRunner, ClaudeRunnerError
from prospectai.services.preferences import (
    ResearchPreferences,
    load_preferences,
    save_preferences,
)
from prospectai.services.profile_service import ProfileService
from prospectai.services.research_import import (
    AlreadyImportedError,
    ResultFileError,
    import_pending_results,
    import_run_result,
    parse_result_text,
)
from prospectai.services.research_tasks import (
    AGENT_FIELDS,
    AGENT_POSITIONS,
    POSITION_LABELS,
    RunRequest,
    TaskError,
    cowork_instruction,
    create_run,
    max_count,
    run_defaults,
    run_fields,
    run_position,
)
from prospectai.services.run_prompts import RunPromptError, prompt_for_run

router = APIRouter(prefix="/api/research", tags=["research"])


def _draft_id(session: Session, run: ResearchRun) -> int | None:
    if run.agent != ResearchAgent.EMAIL_WRITER:
        return None
    return session.scalar(sa.select(Draft.id).where(Draft.research_run_id == run.id).limit(1))


def _resume_id(session: Session, run: ResearchRun) -> int | None:
    if run.agent not in (ResearchAgent.RESUME_WRITER, ResearchAgent.RESUME_REVIEWER):
        return None
    return session.scalar(
        sa.select(Resume.id)
        .where(sa.or_(Resume.writer_run_id == run.id, Resume.reviewer_run_id == run.id))
        .limit(1)
    )


def _run_out(
    run: ResearchRun,
    *,
    with_report: bool = False,
    campaign_name: str | None = None,
    draft_id: int | None = None,
    resume_id: int | None = None,
) -> RunOut:
    return RunOut(
        draft_id=draft_id,
        resume_id=resume_id,
        id=run.id,
        agent=run.agent,
        mode=run.mode.value,
        status=run.status,
        campaign_id=run.campaign_id,
        campaign_name=campaign_name,
        task_id=run.task_uuid,
        task_file=run.task_file,
        result_file=run.result_file,
        position=run_position(run),
        fields=run_fields(run),
        requested_count=run.requested_count,
        imported_count=run.imported_count,
        duplicate_count=run.duplicate_count,
        rejected_count=run.rejected_count,
        error_message=run.error_message,
        is_demo=run.is_demo,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        import_report=run.import_report if with_report else None,
    )


def _get_run(session: Session, run_id: int) -> ResearchRun:
    run = session.get(ResearchRun, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Research run not found.")
    return run


def _runner(request: Request) -> ClaudeRunner:
    return request.app.state.claude_runner


@router.get("/agents", response_model=list[AgentOut])
def list_agents(session: SessionDep) -> list[AgentOut]:
    profile = ProfileService(session).get()
    listed = []
    for spec in AGENTS.values():
        agent = ResearchAgent(spec.id)
        defaults = run_defaults(session, profile, agent)
        listed.append(
            AgentOut(
                id=spec.id,
                title=spec.title,
                description=spec.description_for_user,
                kind=AGENT_KIND.get(agent) if spec.returns_prospects else None,
                runs_research=spec.returns_prospects,
                positions=[
                    PositionOut(id=position, label=POSITION_LABELS[position])
                    for position in AGENT_POSITIONS.get(agent, ())
                ],
                fields=list(AGENT_FIELDS.get(agent, ())),
                max_count=max_count(agent),
                default_campaign_id=defaults.campaign_id,
                default_count=defaults.count,
                campaign_counts=defaults.campaign_counts,
            )
        )
    return listed


@router.post("/runs", response_model=RunOut, status_code=status.HTTP_201_CREATED)
def create_research_run(body: RunCreate, session: SessionDep, paths: PathsDep) -> RunOut:
    request = RunRequest(
        agent=body.agent,
        mode=ResearchMode(body.mode),
        count=body.count,
        keywords=body.keywords,
        countries=body.countries,
        organizations=body.organizations,
        campaign_id=body.campaign_id,
        position=body.position,
        fields=body.fields,
    )
    try:
        run = create_run(session, paths, request)
    except TaskError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return _run_out(run)


@router.get("/runs", response_model=list[RunOut])
def list_runs(
    session: SessionDep,
    campaign_id: int | None = None,
    status_: Annotated[list[ResearchRunStatus] | None, Query(alias="status")] = None,
    agent: ResearchAgent | None = None,
    include_demo: bool = True,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[RunOut]:
    """Research history, newest first."""
    statement = sa.select(ResearchRun)
    if campaign_id is not None:
        statement = statement.where(ResearchRun.campaign_id == campaign_id)
    if status_:
        statement = statement.where(ResearchRun.status.in_(status_))
    if agent is not None:
        statement = statement.where(ResearchRun.agent == agent)
    if not include_demo:
        statement = statement.where(ResearchRun.is_demo.is_(False))
    runs = list(
        session.scalars(
            statement.order_by(ResearchRun.created_at.desc(), ResearchRun.id.desc())
            .limit(limit)
            .offset(offset)
        )
    )
    names = _campaign_names(session, {r.campaign_id for r in runs if r.campaign_id})
    return [_run_out(run, campaign_name=names.get(run.campaign_id)) for run in runs]


def _campaign_names(session: Session, ids: set[int]) -> dict[int | None, str]:
    if not ids:
        return {}
    rows = session.execute(sa.select(Campaign.id, Campaign.name).where(Campaign.id.in_(ids)))
    return {campaign_id: name for campaign_id, name in rows}


@router.get("/runs/{run_id}", response_model=RunOut)
def get_run(run_id: int, session: SessionDep) -> RunOut:
    run = _get_run(session, run_id)
    names = _campaign_names(session, {run.campaign_id} if run.campaign_id else set())
    return _run_out(
        run,
        with_report=True,
        campaign_name=names.get(run.campaign_id),
        draft_id=_draft_id(session, run),
        resume_id=_resume_id(session, run),
    )


@router.get("/runs/{run_id}/prompt", response_model=PromptOut)
def get_prompt(run_id: int, session: SessionDep, paths: PathsDep) -> PromptOut:
    run = _get_run(session, run_id)
    mode = run.mode if run.mode != ResearchMode.ADAPTER else ResearchMode.MANUAL
    try:
        prompt = prompt_for_run(run, mode)
    except RunPromptError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    return PromptOut(
        prompt=prompt.text,
        task_file=run.task_file or f"tasks/{prompt.task_id}.json",
        result_file=prompt.result_file,
        exchange_root=str(paths.exchange_root),
        cowork_instruction=cowork_instruction(prompt.task_id),
    )


@router.post("/runs/{run_id}/import", response_model=ImportOut)
def import_pasted_result(
    run_id: int, body: ImportIn, session: SessionDep, paths: PathsDep
) -> ImportOut:
    run = _get_run(session, run_id)
    try:
        data = parse_result_text(body.content)
        summary = import_run_result(session, paths, run, data, load_preferences(paths).outreach)
    except AlreadyImportedError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    except ResultFileError as exc:
        # The run stays open, so the user can fix the JSON and paste it again.
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    session.refresh(run)
    return ImportOut(
        run=_run_out(
            run,
            with_report=True,
            draft_id=_draft_id(session, run),
            resume_id=_resume_id(session, run),
        ),
        notes=summary.notes,
    )


@router.post("/import-folder", response_model=list[FolderImportOut])
def import_results_folder(session: SessionDep, paths: PathsDep) -> list[FolderImportOut]:
    return [
        FolderImportOut.model_validate(outcome, from_attributes=True)
        for outcome in import_pending_results(session, paths)
    ]


@router.post("/runs/{run_id}/claude", response_model=RunOut, status_code=status.HTTP_202_ACCEPTED)
def start_claude_code(run_id: int, request: Request, session: SessionDep) -> RunOut:
    _get_run(session, run_id)
    try:
        _runner(request).start(run_id)
    except ClaudeRunnerError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    session.expire_all()
    return _run_out(_get_run(session, run_id))


@router.post("/runs/{run_id}/cancel", response_model=RunOut)
def cancel_run(run_id: int, request: Request, session: SessionDep) -> RunOut:
    run = _get_run(session, run_id)
    if _runner(request).cancel(run_id):
        return _run_out(run)
    session.refresh(run)  # it may have finished since it was read
    # A Claude run that is "running" without a process was interrupted, so it can be cancelled.
    # A public source import runs inside its own request and ends by itself.
    importing = run.status == ResearchRunStatus.RUNNING and run.mode == ResearchMode.ADAPTER
    if importing or run.status == ResearchRunStatus.IMPORTED:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"A {run.status.value} run cannot be cancelled."
        )
    run.status = ResearchRunStatus.CANCELLED
    session.commit()
    return _run_out(run)


@router.get("/settings", response_model=ResearchPreferences)
def get_settings(paths: PathsDep) -> ResearchPreferences:
    return load_preferences(paths)


@router.put("/settings", response_model=ResearchPreferences)
def update_settings(
    body: ResearchPreferences, request: Request, paths: PathsDep
) -> ResearchPreferences:
    save_preferences(paths, body)
    watcher = request.app.state.result_watcher
    if body.watch_results:
        watcher.start()
    else:
        watcher.stop()
    return body


@router.get("/summary", response_model=SummaryOut)
def research_summary(request: Request, session: SessionDep) -> SummaryOut:
    return prospect_queries.summary(session, _runner(request).active_run_id)


@router.post("/demo", response_model=list[FolderImportOut], status_code=status.HTTP_201_CREATED)
def load_demo(session: SessionDep, paths: PathsDep) -> list[FolderImportOut]:
    try:
        outcomes = demo.load_demo(session, paths)
    except TaskError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return [FolderImportOut.model_validate(o, from_attributes=True) for o in outcomes]


@router.delete("/demo")
def remove_demo(
    session: SessionDep,
    paths: PathsDep,
    confirm: Annotated[str, Query(pattern="^DELETE$")],
) -> dict[str, int]:
    del confirm
    return {"removed": demo.remove_demo(session, paths)}
