"""Email Writer runs for startups and professors: what Claude sees and what is done around it."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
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
    EligibilityStatus,
    OutreachPurpose,
    ProspectKind,
    ResearchMode,
    ResearchRunStatus,
    SnapshotMethod,
    SourceType,
)
from prospectai.db.models import (
    Contact,
    Draft,
    Evidence,
    Opportunity,
    PostingSnapshot,
    Prospect,
    ProviderUsage,
    ResearchRun,
)
from prospectai.paths import AppPaths
from prospectai.schemas.drafts import DraftTask
from prospectai.services import draft_tasks
from prospectai.services.direct_text import ListedNames
from prospectai.services.draft_tasks import DIRECT_RULES, DRAFT_RULES, create_draft_run
from prospectai.services.eligibility import ProspectEligibility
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
from tests.research_data import make_item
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
from tests.test_outreach import by_value, eligibility, import_items

NO_JOB, STARTUP_RULE, PROFESSOR_RULE, NO_ATTACHMENT = DIRECT_RULES
FORM = "https://acme.example.com/contact"
GERMAN = "Wir bauen eine Plattform für den Handel und sind auch mit der Logistik vertraut. " * 5


def task_of(paths: AppPaths, run: dict[str, Any]) -> dict[str, Any]:
    return json.loads((paths.tasks_dir / f"{run['task_id']}.json").read_text("utf-8"))


def shown(paths: AppPaths, run: dict[str, Any]) -> str:
    """Everything that is written for Claude: the task and the prompt."""
    files = (f"{run['task_id']}.json", f"{run['task_id']}.prompt.md")
    return "\n".join((paths.tasks_dir / name).read_text("utf-8") for name in files)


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
    }
    assert task["opportunity"]["organization"] == "Acme Example"
    assert task["rules"] == [*DRAFT_RULES, NO_JOB, STARTUP_RULE, NO_ATTACHMENT]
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
    assert task["opportunity"]["organization"] == "Data Systems Group, Example University"
    assert task["rules"] == [*DRAFT_RULES, NO_JOB, PROFESSOR_RULE, NO_ATTACHMENT]
    assert "Never say or suggest that the user read it." in PROFESSOR_RULE


def test_agent_file_explains_the_new_fields() -> None:
    text = " ".join(read_text("email_writer.md").split())
    for name in ("approach", "position", "signal", "language", "recipient.name", "recipient.role"):
        assert f"`{name}`" in text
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

    def recipient() -> dict[str, Any]:
        run = start_run(onboarded, prospect, value)
        assert onboarded.post(f"/api/research/runs/{run['id']}/cancel").status_code == 200
        return task_of(app_paths, run)["recipient"]

    assert recipient() == {"kind": kind, "name": "Sam Sample", "role": "CTO"}
    if value == CTO:
        return
    do_not_contact(onboarded, session, "Sam Sample")
    assert recipient() == {"kind": kind, "name": "Robin Sample", "role": "CEO"}
    do_not_contact(onboarded, session, "Robin Sample")
    assert recipient() == {"kind": kind, "name": None, "role": None}


def test_run_for_a_contact_form(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    add_channel(session, prospect.organization, ChannelType.CONTACT_FORM, FORM)
    run = start_run(onboarded, prospect, FORM)
    body = "Dear Sam Sample,\n\nI am looking for a junior full-time job.\n\nKind regards,"
    imported = paste(onboarded, run, result(run["task_id"], body=body))
    assert imported.status_code == 200, imported.text
    draft = onboarded.get(f"/api/drafts/{imported.json()['run']['draft_id']}").json()
    assert draft["recipient"] == FORM and draft["resume_choices"] == []
    assert onboarded.post(f"/api/drafts/{draft['id']}/approve").status_code == 200
    exported = onboarded.post(f"/api/drafts/{draft['id']}/export").json()
    assert exported["is_email"] is False


def test_unreadable_request_and_signal_are_left_out(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_startup(session, direct_request={"position": "king"}, signal={"type": "?"})
    run = start_run(onboarded, prospect, CTO)
    task = task_of(app_paths, run)
    assert task["approach"] == "startup"
    assert task["position"] is None and task["signal"] is None
    assert paste(onboarded, run, result(run["task_id"])).status_code == 200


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
        "not a link",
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


@pytest.mark.parametrize(
    "url",
    [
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
    assert task["signal"]["title"] == ("(name removed), (name removed): why Acme Example grows")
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


def listed_names(listed: str, *others: str) -> ListedNames:
    people = [Contact(id=index, full_name=name) for index, name in enumerate((listed, *others))]
    eligibility = ProspectEligibility(
        EligibilityStatus.ELIGIBLE, [], OutreachPurpose.APPLICATION, [], people, frozenset({0})
    )
    return ListedNames(eligibility, ["Acme Example", "Sample Works"])


@pytest.mark.parametrize(
    ("name", "text", "cleaned"),
    [
        ("Sam Sample", "Sam Samples Gruppe", "(name removed) Gruppe"),
        ("Sam Sample", "S. Sample, R. Other", "S. (name removed), R. Other"),
        ("Sam Sample", "Sam\nSample writes", "(name removed) writes"),
        ("Sam Sample", "Sa\u0301m Sample writes", "(name removed) writes"),
        ("Sam Sample", "Sample Works hired Robin Sample.", "Sample Works hired Robin Sample."),
        ("Sam Sample", "The same sample, a balsam", "The same sample, a balsam"),
        ("Prof. Dr. Sam J. Sample", "Sam Sample writes", "(name removed) (name removed) writes"),
        ("Kim van der Sample", "Der Preis, van Dyck", "Der Preis, van Dyck"),
        ("Kim-Lee Sample-Example", "Kim-Lee Sample-Example writes", "(name removed) writes"),
        ("Zoë Größe", "ZOE GRÖSSE und Zoes Team", "(name removed) und (name removed) Team"),
        ("Cher", "cher and Cher sing", "(name removed) and (name removed) sing"),
        ("Dr. (*+", "Any (*+ text", "Any (*+ text"),
    ],
)
def test_names_in_other_spellings(name: str, text: str, cleaned: str) -> None:
    assert listed_names(name, "Robin Sample").removed_from(text) == cleaned


@pytest.mark.parametrize("unit", ["Sam ", "samsample", "s", "Sam Sam Sample ", "\u0301", "sample-"])
def test_long_texts_stay_fast(unit: str) -> None:
    names = listed_names("Sam Sample", "Robin Sample")
    started = time.perf_counter()
    names.removed_from(unit * (32_000 // len(unit)))
    assert time.perf_counter() - started < 2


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
    assert task["recipient"] == {"kind": "organization_address", "name": None, "role": None}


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
    assert onboarded.post(f"/api/drafts/{draft_id}/approve").status_code == 409
    confirmed = onboarded.post(f"/api/drafts/{draft_id}/approve", json={"confirm_warnings": True})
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
    prospect = import_items(onboarded, [make_item(summary=f"Ask {JOBS} or +44 20 7946 0123.")])[0]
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
    # Only quotations are cleaned, and only of written addresses.
    assert task["opportunity"]["description"] == f"Ask {JOBS} or +44 20 7946 0123."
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


def test_shared_channel_of_a_group(
    onboarded: TestClient, session: Session, app_paths: AppPaths
) -> None:
    prospect = make_professor(session)
    form = f"https://www.{UNIVERSITY_DOMAIN}/contact"
    share_channel(session, prospect, ChannelType.CONTACT_FORM, form)
    task = task_of(app_paths, start_run(onboarded, prospect, form))
    assert task["recipient"]["kind"] == "contact_form"
    assert task["recipient"]["name"] == "Sam Sample"
