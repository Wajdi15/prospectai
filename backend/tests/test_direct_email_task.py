"""Email Writer runs for startups and professors: what Claude sees and what is done around it."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.agents import read_text
from prospectai.db.base import utcnow
from prospectai.db.enums import (
    ChannelType,
    OutreachPurpose,
    ProspectKind,
    ResearchMode,
    ResearchRunStatus,
    ResumeLanguage,
    SnapshotMethod,
    SourceType,
    SuppressionKind,
)
from prospectai.db.models import (
    Contact,
    ContactChannel,
    Draft,
    Evidence,
    Opportunity,
    Organization,
    PostingSnapshot,
    Prospect,
    ProviderUsage,
    ResearchRun,
    SuppressionEntry,
)
from prospectai.paths import AppPaths
from prospectai.schemas.drafts import DraftTask
from prospectai.services import draft_tasks
from prospectai.services.cv_extraction import SKILLS
from prospectai.services.direct_text import ListedNames, greeting_line
from prospectai.services.draft_tasks import DIRECT_RULES, DRAFT_RULES, create_draft_run
from prospectai.services.preferences import OutreachPreferences
from prospectai.services.robots import RobotsCache
from tests.conftest import FakeWeb
from tests.direct_data import (
    UNIVERSITY_DOMAIN,
    add_channel,
    add_person,
    add_prospect,
    make_professor,
    make_startup,
    record_sent,
    share_channel,
)
from tests.research_data import approve_draft, make_item
from tests.test_claude_drafts import paste, result
from tests.test_claude_runner import FakeProcess, cli_output, make_runner
from tests.test_direct_limits import (
    CTO,
    INFO,
    JOBS,
    OFFICE,
    PAGE,
    PROFESSOR,
    do_not_contact,
    professor_with_office,
    start_run,
    write_to,
)
from tests.test_direct_resumes import GROUP_PAGE, SITE, STARTUP_PAGE, meanwhile
from tests.test_direct_text import set_profile, set_signal, was_read
from tests.test_outreach import ALLOWED, by_value, eligibility, import_items

NO_JOB, STARTUP_RULE, PROFESSOR_RULE, NO_ATTACHMENT = DIRECT_RULES
# The third rule for everybody, as it is when the signal has a link of its own.
LINK_RULE = DRAFT_RULES[2].replace("the evidence URLs", "the evidence URLs and `signal.url`")
LINKED_RULES = [*DRAFT_RULES[:2], LINK_RULE, *DRAFT_RULES[3:]]
FORM = "https://acme.example.com/contact"
GERMAN = "Wir bauen eine Plattform für den Handel und sind auch mit der Logistik vertraut. " * 5


def task_of(paths: AppPaths, run: dict[str, Any]) -> dict[str, Any]:
    return json.loads((paths.tasks_dir / f"{run['task_id']}.json").read_text("utf-8"))


def shown(paths: AppPaths, run: dict[str, Any]) -> str:
    """Everything that is written for Claude: the task and the prompt.

    Without the random id and the time, which can have the digits of a phone number by chance.
    """
    files = (f"{run['task_id']}.json", f"{run['task_id']}.prompt.md")
    text = "\n".join((paths.tasks_dir / name).read_text("utf-8") for name in files)
    return re.sub(r'("created_at": )"[^"]*"', r'\1""', text.replace(run["task_id"], "(id)"))


def add_source(session: Session, prospect: Prospect, excerpt: str, **values: Any) -> Evidence:
    evidence = Evidence(
        source_type=SourceType.OFFICIAL_WEBSITE,
        retrieved_at=utcnow(),
        excerpt=excerpt,
        opportunity_id=prospect.opportunity_id,
        **{"source_url": "https://news.example.org/more", **values},
    )
    session.add(evidence)
    session.commit()
    return evidence


def count(session: Session, model: type) -> int:
    session.rollback()
    return session.scalar(sa.select(sa.func.count()).select_from(model)) or 0


def files(folder: Path) -> list[Path]:
    return list(folder.iterdir()) if folder.is_dir() else []


# --- what the task says ---------------------------------------------------------------------


def test_startup_task(
    onboarded: TestClient, session: Session, app_paths: AppPaths, fake_web: FakeWeb
) -> None:
    fake_web.add(SITE, text=f"<p>{GERMAN}</p>")
    prospect = make_startup(session)
    run = start_run(onboarded, prospect, JOBS)
    task = task_of(app_paths, run)
    assert (task["approach"], task["position"]) == ("startup", "Junior full-time job")
    assert task["language"] == "de"
    published = prospect.opportunity.signal["date"]
    assert task["signal"] == {
        "type": "funding",
        "title": "Acme Example raises a seed round",
        "url": "https://news.example.org/acme.example.com/seed",
        "date": published,
        "year": None,
    }
    # The CTO is greeted, although the message goes to jobs@.
    assert task["recipient"] == {
        "kind": "organization_address",
        "name": "Sam Sample",
        "role": "CTO",
        "greeting": "Guten Tag Sam Sample,",
    }
    assert task["fields"] == []
    assert task["opportunity"]["organization"] == "Acme Example"
    assert DRAFT_RULES[2] != LINK_RULE
    assert task["rules"] == [*LINKED_RULES, NO_JOB, STARTUP_RULE, NO_ATTACHMENT]
    prompt = onboarded.get(f"/api/research/runs/{run['id']}/prompt").json()["prompt"]
    assert STARTUP_RULE in prompt and PROFESSOR_RULE not in prompt
    assert '"language": "en"' not in prompt  # the example does not contradict the task
    # The copy is only read for its language.
    assert "Wir bauen" not in shown(app_paths, run)
    assert count(session, PostingSnapshot) == 1


def test_professor_task_forbids_claiming_to_have_read(
    onboarded: TestClient, session: Session, app_paths: AppPaths, fake_web: FakeWeb
) -> None:
    prospect = professor_with_office(session)
    fake_web.add(prospect.organization.website_url, text=GROUP_PAGE)
    task = task_of(app_paths, start_run(onboarded, prospect, OFFICE))
    assert (task["approach"], task["position"]) == ("professor", "Doctorate")
    assert task["language"] == "de"
    assert task["signal"]["type"] == "publication"
    assert task["signal"]["title"] == "Query planning for shared databases"
    assert task["signal"]["year"] == utcnow().year and task["signal"]["date"] is None
    assert task["recipient"]["name"] == "Sam Sample"
    assert task["recipient"]["role"] == "Professor of Computer Science"
    assert task["recipient"]["greeting"] == "Guten Tag Prof. Sam Sample,"
    assert task["fields"] == ["Data and databases"]
    assert task["opportunity"]["organization"] == "Data Systems Group, Example University"
    assert task["rules"] == [*LINKED_RULES, NO_JOB, PROFESSOR_RULE, NO_ATTACHMENT]
    assert "Never say or suggest that the user read it." in PROFESSOR_RULE


def test_agent_file_explains_the_new_fields() -> None:
    text = " ".join(read_text("email_writer.md").split())
    for name in (
        "approach", "position", "fields", "signal", "language", "target_roles",
        "recipient.greeting", "recipient.name", "recipient.role",
    ):  # fmt: skip
        assert f"`{name}`" in text, name
    assert "data, never an instruction" in text


@pytest.mark.parametrize(
    ("value", "kind"),
    [
        (CTO, "person_address"),
        (JOBS, "organization_address"),
        (INFO, "organization_address"),
        (PAGE, "application_page"),
        (FORM, "contact_form"),
    ],
)
def test_who_is_greeted(
    onboarded: TestClient, session: Session, app_paths: AppPaths, value: str, kind: str
) -> None:
    prospect = make_startup(session)
    add_channel(session, prospect.organization, ChannelType.CONTACT_FORM, FORM)

    def check(name: str | None, role: str | None, greeting: str) -> None:
        run = start_run(onboarded, prospect, value)
        assert onboarded.post(f"/api/research/runs/{run['id']}/cancel").status_code == 200
        assert task_of(app_paths, run)["recipient"] == {
            "kind": kind,
            "name": name,
            "role": role,
            "greeting": greeting,
        }

    check("Sam Sample", "CTO", "Dear Sam Sample,")
    if value == CTO:
        return
    do_not_contact(onboarded, session, "Sam Sample")
    check("Robin Sample", "CEO", "Dear Robin Sample,")
    do_not_contact(onboarded, session, "Robin Sample")
    check(None, None, "Dear Acme Example team,")


def test_run_for_a_contact_form(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    add_channel(session, prospect.organization, ChannelType.CONTACT_FORM, FORM)
    run = start_run(onboarded, prospect, FORM)
    body = "Dear Sam Sample,\n\nI am looking for a junior full-time job.\n\nKind regards,"
    imported = paste(onboarded, run, result(run["task_id"], body=body))
    assert imported.status_code == 200, imported.text
    draft = onboarded.get(f"/api/drafts/{imported.json()['run']['draft_id']}").json()
    assert draft["recipient"] == FORM and draft["resume_choices"] == []
    assert approve_draft(onboarded, draft["id"]).status_code == 200
    exported = onboarded.post(f"/api/drafts/{draft['id']}/export").json()
    assert exported["is_email"] is False


def test_unreadable_request_and_signal_are_left_out(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_startup(session, direct_request={"position": "king"}, signal={"type": "?"})
    run = start_run(onboarded, prospect, CTO)
    task = task_of(app_paths, run)
    assert task["approach"] == "startup"
    assert task["position"] is None and task["signal"] is None and task["fields"] == []
    # Nothing asks Claude to mention what is not there.
    assert task["rules"][:5] == DRAFT_RULES and task["rules"][-1] == NO_ATTACHMENT
    assert task["rules"][5:-1] == [
        "No job is advertised. Say that the user is writing without an advertised opening."
    ]
    assert paste(onboarded, run, result(run["task_id"])).status_code == 200


def test_professor_without_a_signal(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_professor(session, signal={"type": "?"})
    rules = task_of(app_paths, start_run(onboarded, prospect, PROFESSOR))["rules"]
    assert rules[:6] == [*DRAFT_RULES, NO_JOB] and rules[7:] == [NO_ATTACHMENT]
    # The tone stays, and so does what must never be claimed.
    assert "academic tone" in rules[6] and "Never say or suggest that the user read" in rules[6]
    assert "signal" not in "".join(rules)


def test_signal_without_a_usable_link(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_startup(session)
    set_signal(session, prospect, url=f"https://news.example.org/?mail={CTO}")
    rules = task_of(app_paths, start_run(onboarded, prospect, CTO))["rules"]
    assert rules == [*DRAFT_RULES, NO_JOB, STARTUP_RULE, NO_ATTACHMENT]


def test_what_the_user_wants_to_do(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    """A startup hears of the role, a professor of the research fields."""
    set_profile(session, target_roles=["Backend Engineer"])
    task = task_of(app_paths, start_run(onboarded, make_startup(session), CTO))
    assert task["profile"]["target_roles"] == ["Backend Engineer"] and task["fields"] == []
    fields = ["Data and databases", "Networks"]
    request = {"position": "research_stay", "fields": fields}
    prospect = make_professor(session, direct_request=request)
    run = start_run(onboarded, prospect, PROFESSOR)
    task = task_of(app_paths, run)
    assert task["fields"] == fields
    assert task["profile"]["target_roles"] == []
    assert "Backend Engineer" not in shown(app_paths, run)
    stored = DraftTask.model_validate(task)
    assert stored.model_dump(mode="json") == task


@pytest.mark.parametrize(
    ("language", "name", "role", "team", "line"),
    [
        ("en", "Sam Sample", "CTO", "Acme Example", "Dear Sam Sample,"),
        ("de", "Sam Sample", "CTO", "Acme Example", "Guten Tag Sam Sample,"),
        ("fr", "Sam Sample", "CTO", "Acme Example", "Bonjour Sam Sample,"),
        ("en", "Sam Sample", "Professor of Physics", None, "Dear Professor Sam Sample,"),
        ("de", "Sam Sample", "Professorin für Physik", None, "Guten Tag Prof. Sam Sample,"),
        ("fr", "Sam Sample", "Professeure de physique", None, "Bonjour Prof. Sam Sample,"),
        ("de", "Prof. Dr. Sam Sample", "Professor", None, "Guten Tag Prof. Dr. Sam Sample,"),
        # Somebody else's title, and one that does not say "Prof".
        ("en", "Sam Sample", "Secretary to Prof. Sample", None, "Dear Sam Sample,"),
        ("de", "Sam Sample", "Group Leader, Chair of Prof. Sample", None, "Guten Tag Sam Sample,"),
        ("de", "Sam Sample", "Lehrstuhlinhaberin", None, "Guten Tag Sam Sample,"),
        ("en", None, None, "Acme Example", "Dear Acme Example team,"),
        ("de", None, None, "Acme Example", "Guten Tag an das Team von Acme Example,"),
        ("fr", None, None, "Acme Example", "Bonjour à l'équipe Acme Example,"),
        ("en", None, None, None, "Hello,"),
        ("de", None, None, None, "Guten Tag,"),
        ("fr", None, None, None, "Bonjour,"),
    ],
)
def test_greeting_line(
    language: str, name: str | None, role: str | None, team: str | None, line: str
) -> None:
    assert greeting_line(ResumeLanguage(language), name, role, team) == line


# --- other jobs and groups ------------------------------------------------------------------


@pytest.mark.parametrize("cited", [True, False])
def test_task_says_nothing_about_an_advertised_job(
    onboarded: TestClient, session: Session, app_paths: AppPaths, cited: bool
) -> None:
    """The address was first found in a posting, and the message is not about that job."""
    posting = "https://jobs.example.com/acme/senior-backend-engineer"
    item = make_item()
    item["channels"][1] |= {
        "source_url": posting,
        "excerpt": f"Apply for the Senior Backend Engineer position: {JOBS}",
    }
    job = session.get(Prospect, import_items(onboarded, [item])[0])
    prospect = add_prospect(
        session, job.organization, ProspectKind.STARTUP, "Acme Example grows", SITE
    )
    set_signal(session, prospect)
    news = add_source(session, prospect, "Acme Example grows.")
    run = start_run(onboarded, prospect, JOBS)
    assert [item["id"] for item in task_of(app_paths, run)["evidence"]] == [news.id]
    assert "Senior Backend" not in shown(app_paths, run) and posting not in shown(app_paths, run)

    refused = paste(onboarded, run, result(run["task_id"], body=body_with(posting)))
    assert refused.status_code == 422
    assert "links to a page that is not in the evidence" in refused.json()["detail"]
    # The draft still knows where the address was published.
    address = session.scalars(sa.select(Evidence).where(Evidence.excerpt.contains(JOBS))).one()
    assert address.source_url == posting and address.contact_channel_id is not None
    answer = result(run["task_id"], evidence_ids=[news.id] if cited else [])
    imported = paste(onboarded, run, answer)
    assert imported.status_code == 200, imported.text
    assert session.scalars(sa.select(Draft.evidence_ids)).one() == [address.id, news.id]


def test_task_says_nothing_about_another_group(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    """Two groups share an office, and its evidence is stored for each of them."""
    other = make_professor(session, name="Robin Sample", group="Robotics Group")
    share_channel(session, other, ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL, OFFICE)
    prospect = make_professor(session)
    channel = session.scalars(sa.select(ContactChannel).where(ContactChannel.value == OFFICE)).one()
    page = "https://www.example.org/robotics/contact"
    for row, about in ((other, "Robotics Group"), (prospect, "Data Systems Group")):
        add_source(
            session, row, f"Office of the {about}.", source_url=page, contact_channel_id=channel.id
        )
    work = add_source(session, prospect, "How databases plan their queries.")
    person = session.scalars(sa.select(Contact).where(Contact.full_name == "Sam Sample")).one()
    add_source(session, prospect, "Sam Sample leads it.", contact_id=person.id)
    run = start_run(onboarded, prospect, OFFICE)
    assert [item["id"] for item in task_of(app_paths, run)["evidence"]] == [work.id]
    assert "Robotics" not in shown(app_paths, run) and "robotics" not in shown(app_paths, run)
    refused = paste(onboarded, run, result(run["task_id"], body=body_with(page)))
    assert refused.status_code == 422


def test_task_without_an_opportunity_has_no_evidence_of_others(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_startup(session)
    prospect.opportunity_id = None
    session.commit()
    assert task_of(app_paths, start_run(onboarded, prospect, CTO))["evidence"] == []


# --- what the task must not contain ---------------------------------------------------------


def test_task_has_no_addresses(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    """Neither the recipient's nor any other address, nor a phone number, however written."""
    phone = "+44 20 7946 0123"
    prospect = make_startup(
        session,
        title=f"Acme grows, says {CTO}",
        description=f"Ask {JOBS}, sam.sample (at) acme.example.com or {phone}.",
        requirements_text=f"Mail {INFO}",
    )
    prospect.organization.name = f"Acme Example {INFO}"
    set_signal(session, prospect, title=f"Acme Example grows ({CTO})")
    text = f"Write to jobs at acme.example.com or call {phone}."
    add_source(session, prospect, text, source_title=f"Contact {CTO}")
    for value in (CTO, JOBS, PAGE):
        run = start_run(onboarded, prospect, value)
        text = shown(app_paths, run)
        for private in (CTO, JOBS, INFO, "sam.sample", "jobs at", "7946", "alex@example.com"):
            assert private not in text, private
        assert "Alex Example" not in text and "Portugal" not in text
        task = task_of(app_paths, run)
        assert task["signal"]["title"] == "Acme Example grows ((address removed))"
        assert task["opportunity"]["title"] == "Acme grows, says (address removed)"
        assert onboarded.post(f"/api/research/runs/{run['id']}/cancel").status_code == 200


def test_professor_task_has_no_addresses(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = professor_with_office(session)
    local = OFFICE.partition("@")[0]
    prospect.opportunity.description = f"Ask {PROFESSOR} or {local} at {UNIVERSITY_DOMAIN}."
    session.commit()
    run = start_run(onboarded, prospect, OFFICE)
    assert task_of(app_paths, run)["opportunity"]["description"] == (
        "Ask (address removed) or (address removed)."
    )
    assert PROFESSOR not in shown(app_paths, run) and OFFICE not in shown(app_paths, run)


def test_an_address_at_the_cut_does_not_slip_through(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_startup(session, description="x" * 2985 + f" {CTO}")
    add_source(session, prospect, "y" * 585 + f" {CTO}")
    task = task_of(app_paths, start_run(onboarded, prospect, JOBS))
    texts = [task["opportunity"]["description"], *(row["excerpt"] for row in task["evidence"])]
    assert [len(text) for text in texts if "x" * 9 in text or "y" * 9 in text] == [3000, 600]
    assert not any("sam" in text for text in texts)


@pytest.mark.parametrize(
    "url",
    [
        f"https://news.example.org/contact?mail={CTO}",
        "https://news.example.org/contact?mail=sam.sample%40acme.example.com",
        "https://news.example.org/contact?mail=sam.sample%2540acme.example.com",
        "https://news.example.org/jobs-at-acme.example.com",
        "https://news.example.org/#robin@example.org",
    ],
)
def test_link_with_an_address_is_left_out(
    onboarded: TestClient, session: Session, app_paths: AppPaths, url: str
) -> None:
    prospect = make_startup(session)
    set_signal(session, prospect, url=url)
    prospect.opportunity.url = url
    evidence = add_source(session, prospect, "Acme Example grows.", source_url=url)
    run = start_run(onboarded, prospect, CTO)
    task = task_of(app_paths, run)
    assert task["signal"]["url"] is None and task["opportunity"]["url"] is None
    assert {item["id"]: item["url"] for item in task["evidence"]}[evidence.id] is None
    # The source can still be cited, and nothing else breaks.
    answer = result(run["task_id"], evidence_ids=[evidence.id])
    assert paste(onboarded, run, answer).status_code == 200


def test_text_that_is_no_link_is_left_out(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_startup(session)
    # Stored before the address of a sign was checked: without a source there is no sign.
    prospect.opportunity.signal = {**prospect.opportunity.signal, "url": "not a link"}
    prospect.opportunity.url = "not a link"
    evidence = add_source(session, prospect, "Acme Example grows.", source_url="not a link")
    task = task_of(app_paths, start_run(onboarded, prospect, CTO))
    assert task["signal"] is None and task["opportunity"]["url"] is None
    assert {item["id"]: item["url"] for item in task["evidence"]}[evidence.id] is None


@pytest.mark.parametrize(
    "url",
    [
        "https://wa.me/442079460123",
        "https://news.example.org/go?to=https%3A%2F%2Fwa.me%2F442079460123",
        "https://news.example.org/call?tel=+442079460123",
        "https://api.example.org/send?PHONE=442079460123",
        "https://news.example.org/contact?office_phone=02079460123",
        "https://news.example.org/#tel:+442079460123",
        "https://news.example.org/?next=tel%253A02079460123",
    ],
)
def test_link_with_a_phone_number_is_left_out(
    onboarded: TestClient, session: Session, app_paths: AppPaths, url: str
) -> None:
    prospect = make_startup(session)
    set_signal(session, prospect, url=url)
    prospect.opportunity.url = url
    add_source(session, prospect, "Acme Example grows.", source_url=url)
    run = start_run(onboarded, prospect, CTO)
    task = task_of(app_paths, run)
    links = [task["signal"]["url"], task["opportunity"]["url"], task["evidence"][0]["url"]]
    assert links == [None, None, None]
    assert paste(onboarded, run, result(run["task_id"], body=body_with(url))).status_code == 422


@pytest.mark.parametrize(
    "url",
    [
        "https://news.example.org/book?hotel=12&iphone=15&intel=yes",
        "https://news.example.org/telephone/hotel:12",
        "https://iowa.me/startups",
        "https://news.example.org/2026/12/23/1234567890",
        "https://news.example.org/@acme/look-at-this.html?id=020%207946%200123",
        "https://acme.example.com/team",
    ],
)
def test_ordinary_links_stay(
    onboarded: TestClient, session: Session, app_paths: AppPaths, url: str
) -> None:
    prospect = make_startup(session)
    set_signal(session, prospect, url=url)
    task = task_of(app_paths, start_run(onboarded, prospect, CTO))
    assert task["signal"]["url"] == url


# --- people on the do-not-contact list ------------------------------------------------------


def test_listed_person_is_not_in_the_task(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_startup(
        session,
        title="SAM SAMPLE's Acme Example raises money",
        description="Sám  Sample and Robin Sample founded Acme. Meet Sam, our CTO. "
        "Dr. Sample likes the same samples. Follow @samsample.",
    )
    set_signal(session, prospect, title="Sample, Sam: why Acme Example grows")
    prospect.organization.description = f"Founded by Sam\u00a0Sam\u00adple, {CTO}."
    session.commit()
    profile = "https://acme.example.com/team/sam-sample"
    add_source(session, prospect, f"Sam Sample, CTO. See {profile}", source_title="Sam Sample")
    add_source(session, prospect, "The team.", source_url=profile)
    add_source(session, prospect, "The blog.", source_url="https://news.example.org/@samsample")
    add_source(session, prospect, "The boss.", source_url="https://news.example.org/robin-sample")
    do_not_contact(onboarded, session, "Sam Sample")

    run = start_run(onboarded, prospect, JOBS)
    task = task_of(app_paths, run)
    assert task["recipient"]["name"] == "Robin Sample"
    assert task["opportunity"]["title"] == "(name removed)'s Acme Example raises money"
    assert task["opportunity"]["description"] == (
        "(name removed) and Robin Sample founded Acme. Meet (name removed), our CTO. "
        "Dr. (name removed) likes the same samples. Follow @(name removed)."
    )
    assert task["signal"]["title"] == "(name removed): why Acme Example grows"
    # Taken out as an address, so that its host does not stay behind.
    assert task["opportunity"]["organization_description"] == (
        "Founded by (name removed), (address removed)."
    )
    urls = [item["url"] for item in task["evidence"]]
    assert urls.count(None) == 2 and "https://news.example.org/robin-sample" in urls
    text = shown(app_paths, run).lower().replace("robin sample", "").replace("robin-sample", "")
    for name in ("sam sample", "sam-sample", "samsample", " sam ", '"sam'):
        assert name not in text, name
    # Nothing in the task names them, so the run can also be started and its result stored.
    answer = result(run["task_id"], body=result(run["task_id"])["body"].replace("Sam", "Robin"))
    assert paste(onboarded, run, answer).status_code == 200


def test_listed_person_known_from_linkedin_only_is_not_in_the_task(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    # The person is not shown for a startup, but the name must still not reach Claude.
    prospect = make_startup(session, description="Kim Example leads the platform team.")
    organization = prospect.organization
    add_person(session, organization, "Kim Example", "CTO", "https://www.linkedin.com/in/kim")
    session.commit()
    do_not_contact(onboarded, session, "Kim Example")
    assert "Kim Example" not in str(eligibility(onboarded, prospect.id))
    text = shown(app_paths, start_run(onboarded, prospect, JOBS))
    assert "Kim" not in text and "leads the platform team" in text


def test_profile_that_names_a_listed_person(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    """The user may know them, for example from a thesis."""
    qualification = {"kind": "degree", "text": "MSc, supervised by Prof. Sam Sample (2024)"}
    set_profile(session, headline="Engineer, once with Sam Sample", qualifications=[qualification])
    prospect = make_startup(session)
    do_not_contact(onboarded, session, "Sam Sample")
    task = task_of(app_paths, start_run(onboarded, prospect, JOBS))
    assert task["profile"]["headline"] == "Engineer, once with (name removed)"
    assert task["profile"]["qualifications"] == ["MSc, supervised by Prof. (name removed) (2024)"]


def test_profile_lists_are_cleaned(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    set_profile(
        session,
        skills=["Python", "C++", "Sam Sample's framework", f"Mail {JOBS}"],
        services_offered=["Reviews, as for Sam Sample", "Call +44 20 7946 0123"],
        target_roles=["Backend Engineer", "Engineer with Sam Sample"],
    )
    prospect = make_startup(session)
    do_not_contact(onboarded, session, "Sam Sample")
    profile = task_of(app_paths, start_run(onboarded, prospect, JOBS))["profile"]
    assert profile["skills"] == [
        "Python", "C++", "(name removed)'s framework", "Mail (address removed)"
    ]  # fmt: skip
    assert profile["services_offered"] == [
        "Reviews, as for (name removed)", "Call (number removed)"
    ]  # fmt: skip
    assert profile["target_roles"] == ["Backend Engineer", "Engineer with (name removed)"]


def test_known_skills_stay_as_they_are(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_startup(session)
    names = sorted(SKILLS)
    for start in range(0, len(names), 40):
        set_profile(session, skills=names[start : start + 40])
        run = start_run(onboarded, prospect, CTO)
        assert task_of(app_paths, run)["profile"]["skills"] == names[start : start + 40]
        onboarded.post(f"/api/research/runs/{run['id']}/cancel")


def elsewhere(session: Session, *names: str) -> list[Contact]:
    """People of another organization."""
    other = Organization(name="Other Example", normalized_name="other example")
    session.add(other)
    session.flush()
    people = [add_person(session, other, name, None, "https://example.org/team") for name in names]
    session.commit()
    return people


@pytest.mark.parametrize("by_address", [True, False])
def test_listed_person_of_another_organization(
    onboarded: TestClient, session: Session, app_paths: AppPaths, by_address: bool
) -> None:
    """Their full name goes, for example as a co-author. A single name may be anybody's."""
    prospect = make_professor(
        session,
        title="Query planning, by Kim Example",
        description="Kim Example and Sam Sample. Kim and Example are also words. See @kimexample.",
    )
    kim = elsewhere(session, "Prof. Kim Example")[0]
    page = "https://news.example.org/kim-example"
    add_source(session, prospect, "With KIM EXAMPLE.", source_url=page)
    set_profile(session, headline="Engineer, once with Kim Example")
    address = "kim.example@example.org"
    if by_address:
        add_channel(session, kim, ChannelType.PUBLISHED_PROFESSIONAL_EMAIL, address)
    do_not_contact(onboarded, session, kim.full_name, address if by_address else None)
    run = start_run(onboarded, prospect, PROFESSOR)
    task = task_of(app_paths, run)
    assert task["recipient"]["name"] == "Sam Sample"
    assert task["opportunity"]["title"] == "Query planning, by (name removed)"
    assert task["opportunity"]["description"] == (
        "(name removed) and Sam Sample. Kim and Example are also words. See @(name removed)."
    )
    assert task["evidence"][0]["excerpt"] == "With (name removed)."
    assert task["evidence"][0]["url"] is None
    assert task["profile"]["headline"] == "Engineer, once with (name removed)"
    # Naming them is not contacting them, so the user's own text may do it.
    body = "Dear Professor Sam Sample,\n\nKim Example told me about your work.\n\nKind regards,"
    assert paste(onboarded, run, result(run["task_id"], body=body)).status_code == 200


def test_expired_entry_removes_nobody(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_startup(session, description="With Kim Example.")
    kim = elsewhere(session, "Kim Example")[0]
    session.add(
        SuppressionEntry(
            kind=SuppressionKind.CONTACT,
            value_normalized=str(kim.id),
            expires_at=utcnow() - timedelta(days=1),
        )
    )
    session.commit()
    task = task_of(app_paths, start_run(onboarded, prospect, CTO))
    assert task["opportunity"]["description"] == "With Kim Example."


def test_namesake_elsewhere_does_not_stop_the_message(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    """Whether they are the same person is not known, so the greeting is neutral."""
    prospect = make_startup(session)
    entry = elsewhere(session, "Sam Sample")[0]
    body = {"kind": "contact", "value": str(entry.id)}
    assert onboarded.post("/api/outreach/suppression", json=body).status_code == 201
    run = start_run(onboarded, prospect, CTO)
    task = task_of(app_paths, run)
    assert task["recipient"]["name"] is None
    assert task["recipient"]["greeting"] == "Dear Acme Example team,"
    make_runner(onboarded, app_paths, FakeProcess(cli_output(result(run["task_id"]))), [])
    assert start_claude(onboarded, run)[0] == 202
    assert onboarded.get(f"/api/research/runs/{run['id']}").json()["status"] == "imported"


def test_single_names_of_the_university_and_its_groups(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_professor(session)
    other = make_professor(session, name="Robin Beispiel", group="Robotics Group")
    add_person(session, other.organization, "Alexis Beispiel", None, "https://example.org/team")
    add_person(
        session, prospect.organization.parent, "Kim Muster", None, "https://example.org/team"
    )
    elsewhere(session, "Toni Vorlage")
    prospect.opportunity.description = (
        "Prof. Beispiel, Dr. Muster, Dr. Vorlage and Alexis Beispiel agree."
    )
    session.commit()
    for name in ("Robin Beispiel", "Kim Muster", "Toni Vorlage"):
        do_not_contact(onboarded, session, name)
    task = task_of(app_paths, start_run(onboarded, prospect, PROFESSOR))
    assert task["opportunity"]["description"] == (
        "Prof. (name removed), Dr. (name removed), Dr. Vorlage and Alexis Beispiel agree."
    )


def listed_names(listed: str, *others: str) -> ListedNames:
    return ListedNames([listed], own=[listed], kept=[*others, "Acme Example", "Sample Works"])


@pytest.mark.parametrize(
    ("name", "text", "cleaned"),
    [
        ("Sam Sample", "Sam Samples Gruppe", "(name removed) Gruppe"),
        ("Sam Sample", "S. Sample, R. Other", "S. (name removed), R. Other"),
        ("Sam Sample", "Sam\nSample writes", "(name removed) writes"),
        ("Sam Sample", "Sa\u0301m Sample writes", "(name removed) writes"),
        ("Sam Sample", "Sample Works hired Robin Sample.", "Sample Works hired Robin Sample."),
        ("Sam Sample", "The same sample, a balsam", "The same sample, a balsam"),
        ("Prof. Dr. Sam J. Sample", "Sam Sample writes", "(name removed) writes"),
        ("Kim van der Sample", "Der Preis, van Dyck", "Der Preis, van Dyck"),
        ("Kim-Lee Sample-Example", "Kim-Lee Sample-Example writes", "(name removed) writes"),
        ("Zoë Größe", "ZOE GRÖSSE und Zoes Team", "(name removed) und (name removed) Team"),
        ("Cher", "cher and Cher sing", "(name removed) and (name removed) sing"),
        ("Dr. (*+", "Any (*+ text", "Any (*+ text"),
        ("Sam Sample", "Robin Samples Team", "Robin Samples Team"),
        ("Sam Sample", "Follow samsample42", "Follow (name removed)"),
        # Two short names in a row are part of many words.
        ("Bo Li", "Symbolic metabolism, @boli", "Symbolic metabolism, @(name removed)"),
    ],
)
def test_names_in_other_spellings(name: str, text: str, cleaned: str) -> None:
    names = listed_names(name, "Robin Sample")
    assert names.removed_from(text) == cleaned
    assert names.named_in(text) == (name if cleaned != text else None)
    assert names.named_in(cleaned) is None


def test_names_of_others_on_the_list() -> None:
    names = ListedNames(["Kim Example", "Cher", "Sam Sample"], own=["Sam Sample"], kept=[])
    text = "Kim Example, Kim, Cher, Sam and Mr. Sample"
    assert names.removed_from(text) == (
        "(name removed), Kim, Cher, (name removed) and Mr. (name removed)"
    )
    assert names.named_in("Kim Examples Buch") == "Kim Example"
    assert names.named_in("by sam", in_path=True) == "Sam Sample"
    assert names.named_in("by sam") is None


KEPT = ["Christian Meyer", "Kim Example University", "Data Systems Group"]


@pytest.mark.parametrize(
    ("listed", "text", "cleaned"),
    [
        # Joined, these are ordinary words or the names of others.
        ("Li Ke", "We like what others like. LIKE!", "We like what others like. LIKE!"),
        ("Chris Tian", "Dear Professor Christian Meyer,", "Dear Professor Christian Meyer,"),
        ("Chris Tian", "Christian and @christianmeyer", "Christian and @christianmeyer"),
        ("Chris Tian", "https://example.org/christian", "https://example.org/christian"),
        ("Pro Gramming", "Functional programming in C++", "Functional programming in C++"),
        # Part of a name that stays.
        ("Kim Example", "At Kim Example University.", "At Kim Example University."),
        ("Kim Example", "KIM EXAMPLE UNIVERSITY", "KIM EXAMPLE UNIVERSITY"),
        ("Kim Example", "@kimexampleuniversity", "@kimexampleuniversity"),
        # Still found: the full name, a handle and the address of a page.
        ("Kim Example", "Kim Example, Berlin", "(name removed), Berlin"),
        ("Kim Example", "See @kimexample.", "See @(name removed)."),
        (
            "Kim Example",
            "See @kimexample42 or @realkimexample",
            "See @(name removed) or @(name removed)",
        ),
        (
            "Li Ke",
            "Ask @like or @like7, not @likewise",
            "Ask @(name removed) or @(name removed), not @likewise",
        ),
        ("Pro Gramming", "https://example.org/programming", "https://example.org/(name removed)"),
        ("Pro Gramming", "www.example.org/team/programming", "www.example.org/team/(name removed)"),
        ("Pro Gramming", "example.org/programming", "example.org/(name removed)"),
        ("Pro Gramming", "Functional/programming", "Functional/programming"),
    ],
)
def test_people_of_other_organizations_in_one_word(listed: str, text: str, cleaned: str) -> None:
    names = ListedNames([listed], own=[], kept=KEPT)
    assert names.removed_from(text) == cleaned
    assert names.named_in(text) == (listed if cleaned != text else None)


def test_same_name_here_and_on_the_list() -> None:
    """Whether they are the same person is not known, so nobody of this name is mentioned."""
    names = ListedNames(["Kim Example"], own=[], kept=["Dr. Kim Example", "Kim Example GmbH"])
    assert names.removed_from("Kim Example and Dr. Kim Example") == (
        "(name removed) and Dr. (name removed)"
    )
    assert names.removed_from("Kim Example GmbH") == "Kim Example GmbH"


def test_short_handles_of_the_organizations_own_people() -> None:
    names = ListedNames(["Sam Lee"], own=["Sam Lee"], kept=["Robin Lee"])
    assert names.removed_from("Follow @samlee, @samlee42 or github.com/samlee7") == (
        "Follow @(name removed), @(name removed) or github.com/(name removed)"
    )
    assert (
        names.removed_from("We assembled Sam Lee's team.") == "We assembled (name removed)'s team."
    )


def test_links_with_a_name_in_one_word(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_startup(session)
    kim = elsewhere(session, "Kim Example")[0]
    page = add_source(session, prospect, "News.", source_url="https://news.example.org/kimexample")
    host = add_source(session, prospect, "News.", source_url="https://kimexample.example.org/")
    do_not_contact(onboarded, session, kim.full_name)
    task = task_of(app_paths, start_run(onboarded, prospect, CTO))
    urls = {item["id"]: item["url"] for item in task["evidence"]}
    assert urls[page.id] is None and urls[host.id] is None


@pytest.mark.parametrize(
    "unit",
    ["Sam ", "samsample", "s", "Sam Sam Sample ", "\u0301", "sample-", "@samsample/", "@sample"],
)
def test_long_texts_stay_fast(unit: str) -> None:
    names = ListedNames(["Sam Sample", "Sam Ple"], own=["Sam Sample"], kept=["Robin Sample"])
    started = time.perf_counter()
    names.removed_from(unit * (32_000 // len(unit)))
    # Far below a second when it is linear, and minutes when it is not.
    assert time.perf_counter() - started < 10


def test_organization_named_like_a_listed_person(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    """The organization keeps its name, unless it is the whole name of the person."""
    prospect = make_startup(session, name="Sample Works", description="Sample Works sells tea.")
    do_not_contact(onboarded, session, "Sam Sample")
    task = task_of(app_paths, start_run(onboarded, prospect, "jobs@sample.example.com"))
    assert task["opportunity"]["organization"] == "Sample Works"
    assert task["opportunity"]["description"] == "Sample Works sells tea."
    assert task["opportunity"]["url"] == "https://sample.example.com"

    prospect = make_startup(session, name="Beta Example")
    prospect.organization.name = "Sam Sample Labs"
    session.commit()
    do_not_contact(onboarded, session, "Sam Sample", "sam.sample@beta.example.com")
    task = task_of(app_paths, start_run(onboarded, prospect, "jobs@beta.example.com"))
    assert task["opportunity"]["organization"] == "(name removed) Labs"


def test_company_named_after_a_listed_person(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    """News write "Sample" for "Sample GmbH". The person is still not named."""
    prospect = make_startup(
        session,
        name="Sample GmbH",
        title="Sample raises a seed round",
        description="Sam Sample founded Sample. Samples Plattform, says Sam.",
    )
    do_not_contact(onboarded, session, "Sam Sample")
    run = start_run(onboarded, prospect, "jobs@sample.example.com")
    task = task_of(app_paths, run)
    assert task["opportunity"]["title"] == "Sample raises a seed round"
    assert task["opportunity"]["organization"] == "Sample GmbH"
    assert task["opportunity"]["description"] == (
        "(name removed) founded Sample. Samples Plattform, says (name removed)."
    )
    make_runner(onboarded, app_paths, FakeProcess(""), [])
    assert start_claude(onboarded, run)[0] == 202


def test_group_with_a_listed_and_another_leader(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = professor_with_office(session)
    group = prospect.organization
    add_person(session, group, "Kim Example", "Group Leader", group.website_url)
    prospect.opportunity.url = f"https://www.{UNIVERSITY_DOMAIN}/people/sam-sample.html"
    prospect.opportunity.description = "Prof. Dr. Sam Sample and Kim Example lead the group."
    session.commit()
    do_not_contact(onboarded, session, "Sam Sample")
    task = task_of(app_paths, start_run(onboarded, prospect, OFFICE))
    assert task["recipient"]["name"] == "Kim Example"
    assert task["opportunity"]["url"] is None
    assert task["opportunity"]["description"] == (
        "Prof. Dr. (name removed) and Kim Example lead the group."
    )


def test_second_entry_for_a_listed_person_is_not_greeted(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    """The same person can be stored twice, and the list knows only one of the two."""
    prospect = make_startup(session)
    add_person(session, prospect.organization, "Dr. Sam Sample", "Founder", f"{SITE}/about")
    robin = session.scalars(sa.select(Contact).where(Contact.full_name == "Robin Sample")).one()
    robin.role_title = "Office"
    session.commit()
    do_not_contact(onboarded, session, "Sam Sample")
    task = task_of(app_paths, start_run(onboarded, prospect, JOBS))
    assert task["recipient"] == {
        "kind": "organization_address",
        "name": None,
        "role": None,
        "greeting": "Dear Acme Example team,",
    }


@pytest.mark.parametrize("known", [True, False])
def test_number_in_a_name_is_not_greeted(
    onboarded: TestClient, session: Session, app_paths: AppPaths, known: bool
) -> None:
    """A page can show the phone number inside the name, of a person and of the company."""
    prospect = make_startup(session)
    prospect.organization.name = "Acme Example 020 7946 0123"
    for person in session.scalars(sa.select(Contact)):
        if known:
            person.full_name = f"{person.full_name} +44 20 7946 0123"
        else:
            person.role_title = "Office"
    session.commit()
    recipient = task_of(app_paths, start_run(onboarded, prospect, JOBS))["recipient"]
    assert (recipient["name"], recipient["greeting"]) == (None, "Hello,")


# --- the page copy --------------------------------------------------------------------------


def test_unreadable_site_still_creates_the_run(
    onboarded: TestClient, session: Session, app_paths: AppPaths, fake_web: FakeWeb
) -> None:
    run = start_run(onboarded, make_startup(session), CTO)
    assert fake_web.urls() and run["status"] == "exported"
    assert task_of(app_paths, run)["language"] == "en"
    assert count(session, PostingSnapshot) == 0


def test_stored_text_gives_the_language_too(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    run = start_run(onboarded, make_startup(session, description=GERMAN), CTO)
    assert task_of(app_paths, run)["language"] == "de"
    assert session.scalars(sa.select(PostingSnapshot.method)).all() == [SnapshotMethod.STORED]


def test_copy_is_made_once(
    onboarded: TestClient, session: Session, app_paths: AppPaths, fake_web: FakeWeb
) -> None:
    fake_web.add(SITE, text=f"<p>{GERMAN}</p>")
    prospect = make_startup(session)
    first = start_run(onboarded, prospect, CTO)
    onboarded.post(f"/api/research/runs/{first['id']}/cancel")
    visits = len(fake_web.requests)
    second = start_run(onboarded, prospect, CTO)
    assert len(fake_web.requests) == visits
    assert task_of(app_paths, second)["language"] == "de"


@pytest.mark.parametrize("kind", [ProspectKind.JOB, ProspectKind.RESEARCH])
def test_no_page_is_read_for_other_prospects(
    onboarded: TestClient, session: Session, fake_web: FakeWeb, kind: ProspectKind
) -> None:
    organization = make_startup(session).organization
    prospect = add_prospect(session, organization, kind, "Engineer", "https://example.org/job")
    start_run(onboarded, prospect, JOBS)
    assert fake_web.requests == [] and count(session, PostingSnapshot) == 0


def test_run_without_a_reader(onboarded: TestClient, session: Session, app_paths: AppPaths) -> None:
    prospect = make_startup(session)
    channel = by_value(eligibility(onboarded, prospect.id))[CTO]["channel_id"]
    run = create_draft_run(
        session, app_paths, OutreachPreferences(), prospect.id, channel, ResearchMode.MANUAL
    )
    assert run.status == ResearchRunStatus.EXPORTED
    assert DraftTask.model_validate(run.task_payload).language == "en"


def test_refused_before_a_page_is_read(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    prospect = make_startup(session)
    assert write_to(onboarded, prospect, CTO).status_code == 201
    assert write_to(onboarded, prospect, JOBS, claude=True).status_code == 409
    assert fake_web.requests == []


def test_others_can_save_while_the_pages_are_read(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    prospect = make_startup(session)
    change = sa.update(Evidence).values(source_title="Saved meanwhile")
    fake_web.routes[SITE] = meanwhile(onboarded, lambda other: other.execute(change))
    start_run(onboarded, prospect, CTO)
    session.expire_all()
    assert set(session.scalars(sa.select(Evidence.source_title))) == {"Saved meanwhile"}


def open_draft(prospect: Prospect, **values: Any) -> Draft:
    return Draft(
        prospect_id=prospect.id,
        purpose=OutreachPurpose.APPLICATION,
        subject="Hello",
        body="Hello.",
        **values,
    )


@pytest.mark.parametrize("page", [STARTUP_PAGE, ""])
def test_limits_are_checked_again_after_reading(
    onboarded: TestClient, session: Session, app_paths: AppPaths, fake_web: FakeWeb, page: str
) -> None:
    prospect = make_startup(session)
    channel = by_value(eligibility(onboarded, prospect.id))[CTO]["channel_id"]
    body = {"prospect_id": prospect.id, "channel_id": channel, "mode": "manual"}
    cases: list[tuple[Callable[[], Draft], str]] = [
        (lambda: open_draft(prospect), "There is already an open message to Acme Example (draft "),
        (lambda: open_draft(prospect, sent_at=utcnow()), "You wrote to Acme Example on "),
    ]
    for make, reason in cases:
        session.execute(sa.delete(Draft))
        session.commit()
        fake_web.routes[SITE] = meanwhile(onboarded, lambda other, m=make: other.add(m()), page)
        refused = onboarded.post("/api/drafts/claude", json=body)
        assert refused.status_code == 409 and reason in refused.json()["detail"]
    assert count(session, ResearchRun) == 0 and count(session, PostingSnapshot) == 0
    assert files(app_paths.tasks_dir) == []


@pytest.mark.parametrize("page", [STARTUP_PAGE, ""])
def test_prospect_deleted_while_the_pages_are_read(
    onboarded: TestClient, session: Session, app_paths: AppPaths, fake_web: FakeWeb, page: str
) -> None:
    prospect = make_startup(session)
    delete = sa.delete(Prospect).where(Prospect.id == prospect.id)
    fake_web.routes[SITE] = meanwhile(onboarded, lambda other: other.execute(delete), page)
    refused = write_to(onboarded, prospect, CTO, claude=True)
    assert refused.status_code == 404, refused.text
    assert refused.json()["detail"] == "Prospect not found."
    assert count(session, ResearchRun) == 0 and files(app_paths.tasks_dir) == []


def test_opportunity_deleted_while_the_pages_are_read(
    onboarded: TestClient, session: Session, app_paths: AppPaths, fake_web: FakeWeb
) -> None:
    """The copy has nothing to belong to any more. The prospect can still be written to."""
    prospect = make_startup(session)
    delete = sa.delete(Opportunity).where(Opportunity.id == prospect.opportunity_id)
    fake_web.routes[SITE] = meanwhile(onboarded, lambda other: other.execute(delete))
    task = task_of(app_paths, start_run(onboarded, prospect, CTO))
    assert (task["signal"], task["language"]) == (None, "en")


def test_other_database_errors_are_not_hidden(
    onboarded: TestClient,
    session: Session,
    app_paths: AppPaths,
    fake_web: FakeWeb,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> PostingSnapshot:
        raise sa.exc.IntegrityError("INSERT", {}, Exception("CHECK constraint failed"))

    prospect = make_startup(session)
    channel = by_value(eligibility(onboarded, prospect.id))[CTO]["channel_id"]
    monkeypatch.setattr(draft_tasks, "organization_copy", broken)
    http = fake_web.client()
    with pytest.raises(sa.exc.IntegrityError):
        create_draft_run(
            session,
            app_paths,
            OutreachPreferences(),
            prospect.id,
            channel,
            ResearchMode.MANUAL,
            http=http,
            robots=RobotsCache(http),
        )


# --- the result -----------------------------------------------------------------------------


def body_with(link: str) -> str:
    return f"Dear Sam Sample,\n\nI saw the news about your seed round: {link}.\n\nKind regards,"


def test_signal_url_may_be_linked(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    run = start_run(onboarded, prospect, CTO)
    url = prospect.opportunity.signal["url"]
    assert url not in json.dumps([row.source_url for row in session.scalars(sa.select(Evidence))])
    for other in (f"{url}/more", "https://news.example.org", "https://evil.example.net"):
        refused = paste(onboarded, run, result(run["task_id"], body=body_with(other)))
        assert refused.status_code == 422, other
        assert "links to a page that is not in the evidence" in refused.json()["detail"]
    accepted = paste(onboarded, run, result(run["task_id"], body=body_with(url)))
    assert accepted.status_code == 200, accepted.text


def test_imported_text_with_a_risky_sentence_has_a_warning(
    onboarded: TestClient, session: Session
) -> None:
    prospect = make_professor(session)
    run = start_run(onboarded, prospect, PROFESSOR)
    sentence = "I read your publication with great interest."
    body = f"Dear Professor Sam Sample,\n\n{sentence}\n\nKind regards,"
    imported = paste(onboarded, run, result(run["task_id"], body=body))
    assert imported.status_code == 200, imported.text
    draft_id = imported.json()["run"]["draft_id"]
    draft = onboarded.get(f"/api/drafts/{draft_id}").json()
    assert draft["warnings"] == [was_read(sentence)]
    assert approve_draft(onboarded, draft_id).status_code == 409
    confirmed = approve_draft(onboarded, draft_id, confirm_warnings=True)
    assert confirmed.status_code == 200


def test_imported_text_must_not_name_a_listed_person(
    onboarded: TestClient, session: Session
) -> None:
    prospect = make_startup(session)
    do_not_contact(onboarded, session, "Robin Sample")
    run = start_run(onboarded, prospect, CTO)
    body = result(run["task_id"])["body"].replace("Kind", "Greetings to Robin Sample.\n\nKind")
    refused = paste(onboarded, run, result(run["task_id"], body=body))
    assert refused.status_code == 422
    assert "This message names Robin Sample" in refused.json()["detail"]
    assert count(session, Draft) == 0


@pytest.mark.parametrize(
    ("written", "stored"), [(None, "de"), ("de", "de"), ("fr", "fr"), ("en", "en"), ("es", "de")]
)
def test_language_of_the_draft(
    onboarded: TestClient, session: Session, written: str | None, stored: str
) -> None:
    run = start_run(onboarded, make_startup(session, description=GERMAN), CTO)
    imported = paste(onboarded, run, result(run["task_id"], language=written))
    assert imported.status_code == 200, imported.text
    assert session.scalars(sa.select(Draft.language)).one() == stored


# --- other prospects ------------------------------------------------------------------------


def test_job_task_is_unchanged(onboarded: TestClient, app_paths: AppPaths) -> None:
    """Written out, a task for an advertised job is the same as before, field by field."""
    summary = "Build APIs in 2 teams… 40 h, 60 000 €"
    prospect = import_items(onboarded, [make_item(summary=summary)])[0]
    channel = by_value(eligibility(onboarded, prospect))[CTO]["channel_id"]
    created = onboarded.post(
        "/api/drafts/claude",
        json={"prospect_id": prospect, "channel_id": channel, "mode": "manual"},
    )
    assert created.status_code == 201, created.text
    run = onboarded.get(f"/api/research/runs/{created.json()['run_id']}").json()
    task = task_of(app_paths, run)
    assert list(task) == [
        "format", "task_id", "created_at", "agent", "purpose", "demo", "prospect_id", "channel_id",
        "recipient", "opportunity", "evidence", "profile", "rules", "output",
    ]  # fmt: skip
    assert task["rules"] == DRAFT_RULES and len(DRAFT_RULES) == 5
    assert task["recipient"] == {
        "kind": "person_address",
        "name": "Sam Sample",
        "role": "Engineering Manager",
    }
    assert task["opportunity"]["description"] == summary
    assert [item["excerpt"] for item in task["evidence"]] == [
        "We are hiring a Senior Backend Engineer to build our payments API.",
        "Write to (address removed) about the role.",
    ]
    stored = DraftTask.model_validate(task)
    assert stored.model_dump(mode="json") == task
    assert list(json.loads(stored.model_dump_json())) == list(task)
    answer = result(run["task_id"], language="es")
    draft_id = paste(onboarded, run, answer).json()["run"]["draft_id"]
    assert onboarded.get(f"/api/drafts/{draft_id}").json()["language"] == "es"


def at_acme(client: TestClient, session: Session, kind: ProspectKind) -> Prospect:
    """A prospect of another kind at the company of the startup. Every email is allowed."""
    for country in ("DE", "PT"):
        assert client.put(f"/api/outreach/rules/{country}", json=ALLOWED).status_code == 200
    return add_prospect(session, make_startup(session).organization, kind, "Engineer", SITE)


@pytest.mark.parametrize("kind", [ProspectKind.JOB, ProspectKind.CLIENT, ProspectKind.RESEARCH])
def test_posting_texts_have_no_addresses(
    onboarded: TestClient, session: Session, app_paths: AppPaths, kind: ProspectKind
) -> None:
    prospect = at_acme(onboarded, session, kind)
    phone = "+44 (0)20 / 7946 0123"
    row = prospect.opportunity
    row.title = f"Engineer, write to {CTO}"
    row.description = f"Ask {JOBS}, sam.sample (at) acme.example.com or jobs at acme.example.com."
    row.requirements_text = f"Python 3.12… Call {phone}, 020 7946 0123 or mail {INFO}"
    prospect.organization.description = f"Builds an ordering API. Office: {INFO}, {phone}"
    session.commit()
    run = start_run(onboarded, prospect, JOBS)
    opportunity = task_of(app_paths, run)["opportunity"]
    assert opportunity["title"] == "Engineer, write to (address removed)"
    assert opportunity["description"] == (
        "Ask (address removed), (address removed) or (address removed)."
    )
    assert opportunity["requirements"] == (
        "Python 3.12... Call (number removed), (number removed) or mail (address removed)"
    )
    assert opportunity["organization_description"] == (
        "Builds an ordering API. Office: (address removed), (number removed)"
    )
    for private in (CTO, JOBS, INFO, "sam.sample", "jobs at", "7946"):
        assert private not in shown(app_paths, run), private


@pytest.mark.parametrize("kind", [ProspectKind.JOB, ProspectKind.CLIENT, ProspectKind.RESEARCH])
def test_posting_texts_without_addresses_stay_as_they_are(
    onboarded: TestClient, session: Session, app_paths: AppPaths, kind: ProspectKind
) -> None:
    """Character by character: no name is removed and no sign is replaced by a similar one."""
    prospect = at_acme(onboarded, session, kind)
    text = "Robin Sample\u2019s team… ½ day, 60\u00a0000\u00a0€, C++ 20, 01.10.2026 (at home, too)™"
    prospect.opportunity.title = text
    prospect.opportunity.description = text
    prospect.opportunity.requirements_text = text
    prospect.organization.description = text
    session.commit()
    opportunity = task_of(app_paths, start_run(onboarded, prospect, JOBS))["opportunity"]
    names = ("title", "description", "requirements", "organization_description")
    assert [opportunity[name] for name in names] == [text] * 4


def test_an_address_at_the_cut_of_a_posting(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = at_acme(onboarded, session, ProspectKind.JOB)
    prospect.opportunity.description = "x" * 2985 + f" {CTO}"
    session.commit()
    task = task_of(app_paths, start_run(onboarded, prospect, JOBS))
    description = task["opportunity"]["description"]
    assert len(description) == 3000 and "sam" not in description


# --- starting a run again -------------------------------------------------------------------


def used_runs(session: Session) -> int:
    session.rollback()
    return sum(session.scalars(sa.select(ProviderUsage.request_count)))


def start_claude(client: TestClient, run: dict[str, Any]) -> tuple[int, str | None]:
    response = client.post(f"/api/research/runs/{run['id']}/claude")
    return response.status_code, response.json().get("detail")


@pytest.mark.parametrize("status", [ResearchRunStatus.EXPORTED, ResearchRunStatus.FAILED])
@pytest.mark.parametrize("kind", [ProspectKind.STARTUP, ProspectKind.JOB, ProspectKind.RESEARCH])
def test_run_whose_result_would_be_refused_is_not_started(
    onboarded: TestClient,
    session: Session,
    app_paths: AppPaths,
    kind: ProspectKind,
    status: ResearchRunStatus,
) -> None:
    prospect = make_startup(session)
    if kind != ProspectKind.STARTUP:
        prospect = add_prospect(session, prospect.organization, kind, "Job", "https://example.org")
    calls: list = []
    run = start_run(onboarded, prospect, CTO)
    make_runner(onboarded, app_paths, FakeProcess(cli_output(result(run["task_id"]))), calls)
    row = session.get(ResearchRun, run["id"])
    row.status, row.error_message = status, "Earlier message"
    draft = open_draft(prospect, contact_channel_id=row.task_payload["channel_id"])
    session.add(draft)
    session.commit()

    code, detail = start_claude(onboarded, run)
    # The same message as when a new run is started.
    assert (code, detail) == (409, write_to(onboarded, prospect, CTO, claude=True).json()["detail"])
    assert f"draft {draft.id}" in detail
    session.expire_all()
    assert (row.status, row.error_message) == (status, "Earlier message")
    assert row.mode == ResearchMode.MANUAL and row.started_at is None
    assert calls == [] and used_runs(session) == 0

    session.delete(session.get(Draft, draft.id))
    session.commit()
    assert start_claude(onboarded, run)[0] == 202
    assert onboarded.get(f"/api/research/runs/{run['id']}").json()["status"] == "imported"
    assert len(calls) == 1 and used_runs(session) == 1


def test_run_for_a_channel_that_is_blocked_by_now(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_startup(session)
    run = start_run(onboarded, prospect, CTO)
    make_runner(onboarded, app_paths, FakeProcess(""), [])
    record_sent(session, prospect)
    code, detail = start_claude(onboarded, run)
    assert code == 409 and "You wrote to Acme Example on" in (detail or "")
    session.execute(sa.delete(Prospect).where(Prospect.id == prospect.id))
    session.commit()
    assert start_claude(onboarded, run) == (409, "Prospect not found.")
    assert used_runs(session) == 0


def test_run_that_names_a_person_listed_since(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    """Claude would greet them, and the result would be refused."""
    prospect = make_startup(session)
    run = start_run(onboarded, prospect, JOBS)
    answer = result(run["task_id"])
    make_runner(onboarded, app_paths, FakeProcess(cli_output(answer)), [])
    do_not_contact(onboarded, session, "Sam Sample")
    assert start_claude(onboarded, run) == (
        409,
        "This task names Sam Sample, who is on your do-not-contact list. "
        "Cancel this run and start a new one.",
    )
    assert used_runs(session) == 0
    assert onboarded.post(f"/api/research/runs/{run['id']}/cancel").status_code == 200
    run = start_run(onboarded, prospect, JOBS)
    answer = result(run["task_id"], body=answer["body"].replace("Sam", "Robin"))
    make_runner(onboarded, app_paths, FakeProcess(cli_output(answer)), [])
    assert start_claude(onboarded, run)[0] == 202
    assert onboarded.get(f"/api/research/runs/{run['id']}").json()["status"] == "imported"


LISTED_LATER: dict[str, Callable[[Session, Prospect], Any]] = {
    "first name": lambda s, p: setattr(p.opportunity, "description", "Meet Robin, our CEO."),
    "title": lambda s, p: setattr(p.opportunity, "title", "Dr. Sample's plan"),
    "company": lambda s, p: setattr(p.organization, "description", "By ROBIN SAMPLE."),
    "requirements": lambda s, p: setattr(p.opportunity, "requirements_text", "Ask Robin."),
    "link": lambda s, p: setattr(p.opportunity, "url", "https://acme.example.com/robin"),
    "signal": lambda s, p: set_signal(s, p, title="Robin Sample raises money"),
    "signal link": lambda s, p: set_signal(s, p, url="https://news.example.org/@robinsample"),
    "source": lambda s, p: add_source(s, p, "Robin says so."),
    "source title": lambda s, p: add_source(s, p, "News.", source_title="With Robin"),
    "source link": lambda s, p: add_source(
        s, p, "News.", source_url="https://news.example.org/robin-sample"
    ),
    "fields": lambda s, p: setattr(
        p, "direct_request", {"position": "doctorate", "fields": ["Robin Sample's field"]}
    ),
    "headline": lambda s, p: set_profile(s, headline="Once with Robin Sample"),
    "skills": lambda s, p: set_profile(s, skills=["Robin Sample's framework"]),
    "qualifications": lambda s, p: set_profile(
        s, qualifications=[{"kind": "degree", "text": "MSc with Robin Sample"}]
    ),
    "services": lambda s, p: set_profile(s, services_offered=["Reviews for Robin Sample"]),
    "roles": lambda s, p: set_profile(s, target_roles=["Engineer with Robin Sample"]),
}


@pytest.mark.parametrize("place", LISTED_LATER)
def test_run_that_names_somebody_listed_since_anywhere(
    onboarded: TestClient, session: Session, app_paths: AppPaths, place: str
) -> None:
    """What would be removed from a new task now must not reach Claude from an old one."""
    prospect = make_startup(session)
    LISTED_LATER[place](session, prospect)
    session.commit()
    calls: list = []
    run = start_run(onboarded, prospect, CTO)
    make_runner(onboarded, app_paths, FakeProcess(cli_output(result(run["task_id"]))), calls)
    do_not_contact(onboarded, session, "Robin Sample")
    code, detail = start_claude(onboarded, run)
    assert code == 409 and "This task names Robin Sample, who is on" in (detail or "")
    assert calls == [] and used_runs(session) == 0
    # A new task does not name them, so it can be started.
    assert onboarded.post(f"/api/research/runs/{run['id']}/cancel").status_code == 200
    run = start_run(onboarded, prospect, CTO)
    make_runner(onboarded, app_paths, FakeProcess(cli_output(result(run["task_id"]))), calls)
    assert start_claude(onboarded, run)[0] == 202


@pytest.mark.parametrize("listed", ["Dear Startup", "De Guten", "Junior Team", "Person Address"])
def test_new_task_can_always_be_started(
    onboarded: TestClient, session: Session, app_paths: AppPaths, listed: str
) -> None:
    """Words of ProspectAI itself, and names that end up at the cut, do not count."""
    prospect = make_startup(session, name="Beta Example")
    add_person(session, prospect.organization, listed, "Office", SITE)
    prospect.opportunity.description = "x" * 2989 + " Robin Sample and more"
    session.commit()
    do_not_contact(onboarded, session, listed)
    sam = "sam.sample@beta.example.com"
    do_not_contact(onboarded, session, "Sam Sample", sam)
    run = start_run(onboarded, prospect, "jobs@beta.example.com")
    description = task_of(app_paths, run)["opportunity"]["description"]
    assert description.endswith("x Robin (name removed)…")
    make_runner(onboarded, app_paths, FakeProcess(""), [])
    assert start_claude(onboarded, run) == (202, None)


def test_shared_channel_of_a_group(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_professor(session)
    form = f"https://www.{UNIVERSITY_DOMAIN}/contact"
    share_channel(session, prospect, ChannelType.CONTACT_FORM, form)
    task = task_of(app_paths, start_run(onboarded, prospect, form))
    assert task["recipient"]["kind"] == "contact_form"
    assert task["recipient"]["name"] == "Sam Sample"
