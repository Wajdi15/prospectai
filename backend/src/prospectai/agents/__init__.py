"""Reusable research agent instructions.

One Markdown file per agent, plus shared rules. The same text is used for:

* prompts (manual chat and the Claude Code runner),
* Claude Code subagent definitions written to `<exchange>/.claude/agents/`,
* plain instruction files for Cowork in `<exchange>/agents/`.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib import resources


@dataclass(frozen=True)
class AgentSpec:
    id: str
    name: str
    title: str
    description: str
    tools: tuple[str, ...]
    returns_prospects: bool

    @property
    def description_for_user(self) -> str:
        """`description` also stands in the files that Claude reads. The pages speak to the user."""
        return self.description.replace("the user's", "your").replace("the user", "you")


AGENTS: dict[str, AgentSpec] = {
    spec.id: spec
    for spec in (
        AgentSpec(
            "job_hunter",
            "job-hunter",
            "Job Hunter",
            "Finds current software engineering job openings that match a ProspectAI "
            "research task, with source evidence for every item.",
            ("WebSearch", "WebFetch"),
            True,
        ),
        AgentSpec(
            "client_hunter",
            "client-hunter",
            "Client Hunter",
            "Finds organizations with a published signal that they may need the user's "
            "services, with source evidence for every item.",
            ("WebSearch", "WebFetch"),
            True,
        ),
        AgentSpec(
            "research_hunter",
            "research-hunter",
            "Research Hunter",
            "Finds PhD positions, research posts and research groups that match a "
            "ProspectAI research task, with source evidence for every item.",
            ("WebSearch", "WebFetch"),
            True,
        ),
        AgentSpec(
            "startup_hunter",
            "startup-hunter",
            "Startup Hunter",
            "Finds young, growing companies the user can write to although no job is "
            "advertised, for a ProspectAI research task, with source evidence for every item.",
            ("WebSearch", "WebFetch"),
            True,
        ),
        AgentSpec(
            "professor_hunter",
            "professor-hunter",
            "Professor Hunter",
            "Finds professors and research groups the user can write to although no position is "
            "advertised, for a ProspectAI research task, with source evidence for every item.",
            ("WebSearch", "WebFetch"),
            True,
        ),
        AgentSpec(
            "company_researcher",
            "company-researcher",
            "Company Researcher",
            "Researches named organizations from a ProspectAI task: official details, "
            "decision-makers and published business contact channels, with evidence.",
            ("WebSearch", "WebFetch"),
            True,
        ),
        AgentSpec(
            "prospect_reviewer",
            "prospect-reviewer",
            "Prospect Reviewer",
            "Re-checks imported ProspectAI prospects against their source pages and flags "
            "stale postings, mismatches and unsupported contact channels.",
            ("WebFetch",),
            False,
        ),
        AgentSpec(
            "email_writer",
            "email-writer",
            "Email Writer",
            "Drafts one individual outreach email from recorded evidence and the user's "
            "approved profile. Never sends anything.",
            (),
            False,
        ),
    )
}


def read_text(name: str) -> str:
    return resources.files(__package__).joinpath(name).read_text(encoding="utf-8")


def shared_rules() -> str:
    return read_text("rules.md").strip()


def instructions(agent_id: str) -> str:
    """Agent instructions followed by the shared rules."""
    if agent_id not in AGENTS:
        raise KeyError(agent_id)
    return f"{read_text(f'{agent_id}.md').strip()}\n\n{shared_rules()}\n"


def result_format_guide() -> str:
    return read_text("result_format.md").strip()
