"""The prompt for any Claude run: research, Email Writer draft and Résumé Writer tasks."""

from __future__ import annotations

from dataclasses import dataclass

from prospectai.db.enums import ResearchAgent, ResearchMode
from prospectai.db.models import ResearchRun
from prospectai.services.draft_tasks import DraftTaskError, draft_task, render_draft_prompt
from prospectai.services.research_tasks import TaskError, render_prompt, run_task
from prospectai.services.resume.review import render_review_prompt, review_task
from prospectai.services.resume.writer import ResumeError, render_resume_prompt, resume_task


class RunPromptError(ValueError):
    pass


@dataclass(frozen=True)
class RunPrompt:
    text: str
    task_id: str
    result_file: str


def prompt_for_run(run: ResearchRun, mode: ResearchMode) -> RunPrompt:
    try:
        if run.agent == ResearchAgent.EMAIL_WRITER:
            task = draft_task(run)
            return RunPrompt(render_draft_prompt(task, mode), task.task_id, task.output.result_file)
        if run.agent == ResearchAgent.RESUME_WRITER:
            writing = resume_task(run)
            return RunPrompt(
                render_resume_prompt(writing, mode), writing.task_id, writing.output.result_file
            )
        if run.agent == ResearchAgent.RESUME_REVIEWER:
            reviewing = review_task(run)
            return RunPrompt(
                render_review_prompt(reviewing, mode),
                reviewing.task_id,
                reviewing.output.result_file,
            )
        research = run_task(run)
        return RunPrompt(
            render_prompt(research, mode), research.task_id, research.output.result_file
        )
    except (TaskError, DraftTaskError, ResumeError) as exc:
        raise RunPromptError(str(exc)) from exc
