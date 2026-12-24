"""Research runs that look for people to write to although no job is advertised."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.agents import read_text, result_format_guide
from prospectai.db.base import utcnow
from prospectai.db.enums import (
    ProspectKind,
    ResearchAgent,
    ResearchMode,
    ResearchRunStatus,
    WantedPosition,
)
from prospectai.db.models import Campaign, ProviderUsage, ResearchRun
from prospectai.paths import AppPaths
from prospectai.schemas.direct import DirectRequest, DirectSignal
from prospectai.schemas.research import ResearchResultDocument, ResultItem
from prospectai.services import research_tasks
from prospectai.services.direct_import import check_startup
from prospectai.services.research_tasks import RunRequest, create_run, known_organizations, run_task
from tests.direct_data import add_prospect, make_professor, make_startup
from tests.research_data import make_item, make_result, new_run
from tests.test_claude_runner import FakeProcess, make_runner

NO_RESEARCH = "This agent does not run research tasks."
DATE_MARK = "<YYYY-MM-DD>"


def ask(client: TestClient, agent: str = "startup_hunter", **extra: Any) -> Any:
    return client.post("/api/research/runs", json={"agent": agent, "mode": "manual", **extra})


def refusal(client: TestClient, agent: str = "startup_hunter", **extra: Any) -> str:
    """The reason a run is refused with. A refused run leaves nothing behind."""
    response = ask(client, agent, **extra)
    assert response.status_code == 422, response.text
    assert client.get("/api/research/runs").json() == []
    return response.json()["detail"]


def startup_run(client: TestClient, **extra: Any) -> dict[str, Any]:
    return new_run(client, "startup_hunter", **{"position": "junior_job", **extra})


def prompt_text(client: TestClient, run: dict[str, Any]) -> str:
    return client.get(f"/api/research/runs/{run['id']}/prompt").json()["prompt"]


def task_of(prompt: str) -> dict[str, Any]:
    return json.loads(prompt.split("```json\n")[-1].split("\n```")[0])


def one_line(text: str) -> str:
    return " ".join(text.split())


# --- what a run needs -----------------------------------------------------------------------


def test_run_needs_role_and_position(onboarded: TestClient) -> None:
    assert refusal(onboarded) == "Choose the position you are looking for."
    wrong = refusal(onboarded, position="doctorate")
    assert wrong == "Startup Hunter does not search for this position: Doctorate."
    assert ask(onboarded, position="astronaut").status_code == 422
    onboarded.put("/api/profile", json={"target_roles": []})
    missing = "Add at least one target role in Profile first."
    assert refusal(onboarded, position="junior_job") == missing
    assert refusal(onboarded) == missing


def test_startup_hunter_refuses_what_it_would_ignore(onboarded: TestClient) -> None:
    fields = refusal(onboarded, position="junior_job", fields=["Fintech"])
    assert fields == "Startup Hunter does not use research fields."
    names = refusal(onboarded, position="junior_job", organizations=["Acme Example"])
    assert names == "Startup Hunter does not use organization names."


@pytest.mark.parametrize(
    ("agent", "title"),
    [
        ("job_hunter", "Job Hunter"),
        ("client_hunter", "Client Hunter"),
        ("research_hunter", "Research Hunter"),
        ("company_researcher", "Company Researcher"),
    ],
)
def test_other_agents_reject_a_position(onboarded: TestClient, agent: str, title: str) -> None:
    extra = {"organizations": ["Acme Example"]}
    position = refusal(onboarded, agent, position="junior_job", **extra)
    assert position == f"{title} does not use a position."
    fields = refusal(onboarded, agent, fields=["Fintech"], **extra)
    assert fields == f"{title} does not use research fields."


def test_count_defaults_to_5_and_stops_at_10(onboarded: TestClient) -> None:
    assert startup_run(onboarded)["requested_count"] == 5
    assert startup_run(onboarded, count=10)["requested_count"] == 10
    body = {"name": "Many startups", "kind": "startup", "daily_target": 50}
    campaign = onboarded.post("/api/campaigns", json=body).json()
    assert startup_run(onboarded, campaign_id=campaign["id"])["requested_count"] == 10
    assert startup_run(onboarded, campaign_id=campaign["id"], count=3)["requested_count"] == 3
    for count in (11, 100, 101):
        response = ask(onboarded, position="junior_job", count=count)
        assert response.status_code == 422
        assert response.json()["detail"] == "This agent finds at most 10 results per run."
    assert ask(onboarded, position="junior_job", count=0).status_code == 422


def test_a_high_target_in_the_profile_is_lowered_too(
    onboarded: TestClient, session: Session
) -> None:
    onboarded.put("/api/profile", json={"daily_targets": {"job": 150, "startup": 50}})
    assert startup_run(onboarded)["requested_count"] == 10
    campaign = session.scalars(sa.select(Campaign).where(Campaign.name == "Startups")).one()
    campaign.daily_target = 0  # no target of its own: the profile's counts
    session.commit()
    assert startup_run(onboarded)["requested_count"] == 10
    # The other agents may be asked for 100, and a higher target no longer breaks the task.
    assert new_run(onboarded)["requested_count"] == 100
    assert new_run(onboarded, count=100)["requested_count"] == 100
    response = ask(onboarded, "job_hunter", count=101)
    assert response.json()["detail"] == "This agent finds at most 100 results per run."


# --- the task -------------------------------------------------------------------------------


def test_task_payload(onboarded: TestClient, app_paths: AppPaths) -> None:
    onboarded.put("/api/profile", json={"summary": "Moved here for my family."})
    run = startup_run(onboarded, position="internship", keywords=["robotics"])
    text = (app_paths.exchange_root / run["task_file"]).read_text(encoding="utf-8")
    task = json.loads(text)
    assert task["profile"] == {
        "headline": "Backend engineer",
        "skills": ["Python", "FastAPI"],
        "target_roles": ["Backend Engineer", "ML Engineer"],
        "target_industries": ["Health tech"],
        "services_offered": [],
        "qualifications": ["MSc in Computer Science"],
    }
    assert task["search"] == {
        "kind": "startup",
        "countries": ["DE", "NL"],
        "keywords": ["robotics"],
        "organizations": [],
        "exclude_urls": [],
        "position": "Internship or graduate job",
        "position_id": "internship",
        "fields": [],
        "exclude_organizations": [],
    }
    assert task_of(prompt_text(onboarded, run)) == task
    # Never shared: name, contact details, current country, work authorization and summary.
    private = ("Alex Example", "@", '"PT"', "Portugal", "requires_sponsorship", "Moved here")
    for word in private:
        assert word not in text


def test_the_position_can_be_read_back_from_the_run(
    onboarded: TestClient, session: Session
) -> None:
    """The import stores it with each prospect, long after the label may have been reworded."""
    for position in research_tasks.AGENT_POSITIONS[ResearchAgent.STARTUP_HUNTER]:
        run = session.get(ResearchRun, startup_run(onboarded, position=position.value)["id"])
        assert run is not None
        search = run_task(run).search
        assert search.position_id is position
        assert search.position == research_tasks.POSITION_LABELS[position]
        assert DirectRequest(position=search.position_id, fields=search.fields)


def test_a_run_shows_its_position(onboarded: TestClient, session: Session) -> None:
    run = startup_run(onboarded, position="internship")
    other = new_run(onboarded)
    assert run["position"] == "Internship or graduate job"
    assert onboarded.get(f"/api/research/runs/{run['id']}").json()["position"] == run["position"]
    assert other["position"] is None
    content = json.dumps(make_result(run["task_id"], []))
    done = onboarded.post(f"/api/research/runs/{run['id']}/import", json={"content": content})
    assert done.json()["run"]["position"] == run["position"]
    stored = session.get(ResearchRun, run["id"])
    assert stored is not None
    stored.task_payload = {"format": "something else"}
    session.commit()
    assert onboarded.get(f"/api/research/runs/{run['id']}").json()["position"] is None


def test_tasks_of_other_agents_look_the_same_as_before(onboarded: TestClient) -> None:
    for agent in ("job_hunter", "client_hunter", "research_hunter", "company_researcher"):
        run = new_run(onboarded, agent, organizations=["Acme Example"])
        search = task_of(prompt_text(onboarded, run))["search"]
        assert list(search) == ["kind", "countries", "keywords", "organizations", "exclude_urls"]


def test_known_startups_are_excluded(onboarded: TestClient, session: Session) -> None:
    now = utcnow()
    make_startup(session, name="Older Example", last_seen_at=now - timedelta(days=9))
    newest = make_startup(session, name="Newer Example", last_seen_at=now - timedelta(days=1))
    make_startup(session, name="Pretend Example", is_demo=True)
    make_professor(session)
    client_only = make_startup(session, name="Client Example")
    client_only.opportunity.kind = ProspectKind.CLIENT
    # A second sign of the same startup does not list it twice.
    add_prospect(
        session, newest.organization, ProspectKind.STARTUP, "New office", "https://example.com/2"
    ).opportunity.last_seen_at = now - timedelta(days=20)
    session.commit()

    search = task_of(prompt_text(onboarded, startup_run(onboarded)))["search"]
    assert search["exclude_organizations"] == ["Newer Example", "Older Example"]
    assert "https://newer.example.com" in search["exclude_urls"]
    assert known_organizations(session, ProspectKind.STARTUP, demo=True) == ["Pretend Example"]


def test_two_startups_with_one_name_take_one_place(
    onboarded: TestClient, session: Session, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(research_tasks, "MAX_EXCLUDE_URLS", 2)
    now = utcnow()
    for number, name in enumerate(("One Example", "Two Example", "Three Example", "Four Example")):
        prospect = make_startup(session, name=name, last_seen_at=now - timedelta(days=number))
        if name == "Two Example":
            prospect.organization.name = "One Example"
    session.commit()
    names = known_organizations(session, ProspectKind.STARTUP, demo=False)
    assert names == ["One Example", "Three Example"]


# --- the agent list -------------------------------------------------------------------------


def test_agent_list_has_positions(onboarded: TestClient) -> None:
    agents = {agent["id"]: agent for agent in onboarded.get("/api/research/agents").json()}
    startup = agents["startup_hunter"]
    assert startup["title"] == "Startup Hunter"
    assert startup["kind"] == "startup" and startup["runs_research"] is True
    assert startup["positions"] == [
        {"id": "junior_job", "label": "Junior full-time job"},
        {"id": "any_software", "label": "Any software role that fits"},
        {"id": "internship", "label": "Internship or graduate job"},
    ]
    assert startup["fields"] == []
    assert startup["max_count"] == 10
    for name in ("job_hunter", "client_hunter", "research_hunter", "company_researcher"):
        assert agents[name]["positions"] == [] and agents[name]["fields"] == []
        assert agents[name]["max_count"] == 100
    assert "professor_hunter" not in agents


@pytest.mark.parametrize("agent", ["professor_hunter", "resume_writer", "resume_reviewer"])
def test_agents_that_are_not_listed_are_refused(
    onboarded: TestClient, session: Session, agent: str
) -> None:
    assert refusal(onboarded, agent) == NO_RESEARCH
    assert refusal(onboarded, agent, position="doctorate", fields=["Fintech"]) == NO_RESEARCH
    assert session.scalars(sa.select(Campaign)).all() == []


def test_a_stored_run_of_an_unlisted_agent_is_refused(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    """For example one that was made by a later version of the app."""
    stored = session.get(ResearchRun, startup_run(onboarded)["id"])
    assert stored is not None and stored.task_payload
    payload = {**stored.task_payload, "agent": "professor_hunter", "task_id": "b" * 32}
    run = ResearchRun(
        campaign_id=stored.campaign_id,
        mode=ResearchMode.MANUAL,
        agent=ResearchAgent.PROFESSOR_HUNTER,
        status=ResearchRunStatus.EXPORTED,
        task_uuid="b" * 32,
        task_payload=payload,
    )
    session.add(run)
    session.commit()

    response = onboarded.get(f"/api/research/runs/{run.id}/prompt")
    assert (response.status_code, response.json()["detail"]) == (404, NO_RESEARCH)
    calls: list[Any] = []
    make_runner(onboarded, app_paths, FakeProcess("{}"), calls)
    response = onboarded.post(f"/api/research/runs/{run.id}/claude")
    assert (response.status_code, response.json()["detail"]) == (409, NO_RESEARCH)
    assert calls == []
    session.expire_all()
    assert run.status == ResearchRunStatus.EXPORTED
    assert session.scalars(sa.select(ProviderUsage)).all() == []  # not counted for the day


def test_a_run_can_be_created_without_the_api(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    request = RunRequest(
        ResearchAgent.STARTUP_HUNTER, ResearchMode.MANUAL, position=WantedPosition.ANY_SOFTWARE
    )
    run = create_run(session, app_paths, request)
    assert run.campaign_id is not None
    assert run_task(run).search.position_id is WantedPosition.ANY_SOFTWARE


# --- the instructions -----------------------------------------------------------------------


def test_prompt_contains_the_rules(onboarded: TestClient) -> None:
    prompt = one_line(prompt_text(onboarded, startup_run(onboarded)))
    assert "# ProspectAI research task: Startup Hunter" in prompt
    for rule in (
        "at most 10 years old",
        "fewer than 250 employees",
        "at most 183 days old",
        "exactly one growth sign",
        "`funding`, `launch` or `growing_team`",
        "The page in `signal.url` must also be in `evidence`",
        "no job is advertised",
        "Social networks",
        "never a source for people",
        "Never guess or decode an address",
        "copied exactly",
        "`application_policy_quote`",
        "`search.exclude_organizations`",
        "at most 300 characters; prefer the headline to a long sentence",
        # The shared rules ask for these, but they describe an advertised job.
        "Leave out `requirements_text`, `posted_at` and `deadline_at`",
        "to quote requirements does not apply here",
        "First say why there are few results",
        'at most 15 companies as "Name: reason", separated by semicolons',
        # The import refuses such a website.
        "A page on GitHub, GitLab, Notion, Linktree, Medium or a similar shared site does not "
        "count as the startup's own website",
        "Never invent, guess",  # the shared rules
    ):
        assert rule in prompt, rule


def test_people_are_listed_in_the_order_of_writing() -> None:
    text = one_line(read_text("startup_hunter.md"))
    order = ["CTO", "CEO", "head of product", "engineering manager", "in charge of hiring"]
    places = [text.index(word) for word in order]
    assert places == sorted(places)


def _examples() -> list[dict[str, Any]]:
    blocks = re.findall(r"```json\n(.*?)\n```", result_format_guide(), flags=re.DOTALL)
    return [json.loads(block) for block in blocks]


def test_result_guide_example_is_valid() -> None:
    document, startup = _examples()
    assert ResearchResultDocument.model_validate({**document, "task_id": "a" * 32})

    # The date is a mark, so that the example is never too old and is never copied as it is.
    assert startup["signal"]["date"] == DATE_MARK
    startup["signal"]["date"] = (utcnow() - timedelta(days=30)).date().isoformat()
    item = ResultItem.model_validate(startup)
    assert ResearchResultDocument.model_validate(make_result("a" * 32, [startup]))
    assert item.kind == ProspectKind.STARTUP and item.signal is not None
    assert DirectSignal.model_validate(item.signal.model_dump())
    # It follows the rules of the agent.
    assert item.signal.url in [evidence.source_url for evidence in item.evidence]
    assert item.url == item.organization.website
    assert item.application_policy_quote and item.application_policy_url
    assert {channel.type for channel in item.channels} >= {"contact_form"}
    assert check_startup(item, today=utcnow().date()).warnings == []


def test_a_client_result_may_still_have_a_key_called_signal(onboarded: TestClient) -> None:
    """Such keys were ignored before startups had them, whatever is in them."""
    run = new_run(onboarded, "client_hunter")
    item = make_item(kind="client", signal="Seed round", group="Platform team")
    body = {"content": json.dumps(make_result(run["task_id"], [item]))}
    report = onboarded.post(f"/api/research/runs/{run['id']}/import", json=body).json()["run"]
    assert (report["imported_count"], report["rejected_count"]) == (1, 0)
