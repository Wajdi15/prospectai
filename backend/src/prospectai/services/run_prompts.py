"""The prompt for any Claude run: research tasks and Email Writer draft tasks."""

from __future__ import annotations

from dataclasses import dataclass

from prospectai.db.enums import ResearchAgent, ResearchMode
from prospectai.db.models import ResearchRun
from prospectai.services.draft_tasks import DraftTaskError, draft_task, render_draft_prompt
from prospectai.services.research_tasks import TaskError, render_prompt, run_task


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
        research = run_task(run)
    except (TaskError, DraftTaskError) as exc:
        raise RunPromptError(str(exc)) from exc
    return RunPrompt(render_prompt(research, mode), research.task_id, research.output.result_file)
