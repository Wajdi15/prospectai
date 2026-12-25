"""No message greets or names somebody on the do-not-contact list, however the text writes them."""

from __future__ import annotations

import time
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ChannelType, ProspectKind
from prospectai.db.models import Contact, Draft, Prospect
from prospectai.paths import AppPaths
from prospectai.services.direct_text import ListedNames
from prospectai.services.identity import can_be_listed_as
from prospectai.services.named_in_text import ListedInMessage
from tests.direct_data import add_person, make_professor, make_startup, share_channel
from tests.research_data import approve_draft, edit_draft
from tests.test_direct_email_task import shown
from tests.test_direct_limits import do_not_contact, export, start_run, write_to
from tests.test_direct_text import paste, result
from tests.test_listed_names import PAIRS
from tests.test_listed_people import (
    JOBS,
    SHARED,
    add_channel,
    allow_client_work,
    company_item,
    import_one,
    newest,
)
from tests.test_professor_import import OFFICE
from tests.test_startup_import import person

pytestmark = pytest.mark.one_app

KINDS = ["startup", "client", "job", "research"]
LIST = "who is on your do-not-contact list"
NAMED = f"This message names {{}}, {LIST}. "
GREETED = f"The greeting can mean {{}}, {LIST}. "
CHANGE = "Take the name out, save the text and approve it again."
GREET = "Greet somebody else or nobody by name, save the text and approve it again."
AGAIN = "Start a new run, or take the name out of the result and import it again."
ALONE = f"“{{}}” can mean {{}}, {LIST}: “{{}}”. Keep it only if you mean somebody else."
CONFIRM = "Check the marked sentences and confirm that they are right before approving."
NEW = (
    "There is something new to check in this text. Read the marked sentences and approve it again."
)


def acme(
    client: TestClient, session: Session, kind: str = "startup", listed: str = "Sam Sample",
    others: tuple[str, ...] = ("Kim Berg",),
) -> Prospect:  # fmt: skip
    """A prospect of this kind at Acme Example, with one person on the list and an office."""
    allow_client_work(client)
    people = [person(name, "CEO") for name in others]
    import_one(client, kind, company_item(kind, person(listed, "Engineer"), *people))
    do_not_contact(client, session, listed)
    return newest(session, kind)


def draft_with(
    client: TestClient, prospect: Prospect, text: str, value: str = JOBS, **changes: Any
) -> dict[str, Any]:
    created = write_to(client, prospect, value)
    assert created.status_code == 201, created.text
    url = f"/api/drafts/{created.json()['id']}"
    response = edit_draft(client, url, body=text, **changes)
    assert response.status_code == 200, response.text
    return {**response.json(), "url": url}


def approve(client: TestClient, draft: dict[str, Any], *, confirm: bool = True) -> tuple[int, str]:
    response = approve_draft(client, draft["url"], confirm_warnings=confirm)
    return response.status_code, response.json().get("detail") or response.json()["status"]


def refusal(client: TestClient, prospect: Prospect, text: str, **changes: Any) -> str | None:
    """Why a message with this text cannot be approved, or None."""
    draft = draft_with(client, prospect, text, **changes)
    code, detail = approve(client, draft)
    assert client.post(f"{draft['url']}/discard").status_code == 200
    return None if code == 200 else detail


# --- the full name --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("listed", "written"),
    [
        ("Sam Sample", ["Sam Sample", "SAM SAMPLE", "Sample, Sam", "Sample Sam", "Samuel Sample",
                        "S. Sample", "Sample, S.", "Sam J. Sample", "Dr. Sam Sample", "Sam\nSample",
                        "Sam van Sample", "Sam Sample-Berg", "Sam Sample\u2019s team"]),
        ("Samuel Sample", ["Sam Sample", "S. Sample", "Samuel J. Sample"]),
        ("J\u00f6rg M\u00fcller", ["Joerg Mueller", "Jorg Muller", "M\u00fcller, J.", "J. Mueller",
                                   "J\u00d6RG M\u00dcLLER"]),
        ("Joerg Mueller", ["J\u00f6rg M\u00fcller", "Jorg Muller"]),
        ("Jorg Muller", ["J\u00f6rg M\u00fcller", "Joerg Mueller"]),
        ("Dipl.-Kfm. Sam Sample, CFA", ["Sam Sample", "Samuel Sample", "Sample, Sam"]),
        ("Sample, Sam", ["Sam Sample", "S. Sample"]),
        ("Our CTO Sam Sample", ["Sam Sample"]),
        ("S. Sample", ["S. Sample", "Sam Sample", "Sara Sample"]),
        ("Sam J. van der Sample", ["Sam Sample", "Sam van der Sample"]),
        ("Kim-Lee O\u2019Sample", ["Kim-Lee OSample", "Kim O'Sample"]),
    ],
)  # fmt: skip
def test_full_name_in_every_spelling(
    onboarded: TestClient, session: Session, listed: str, written: list[str]
) -> None:
    prospect = acme(onboarded, session, listed=listed)
    missed = [
        text
        for text in written
        if (NAMED.format(listed) + CHANGE)
        != refusal(onboarded, prospect, f"Hello,\n\nI heard that {text} leads your team.")
    ]
    assert missed == []
    subject = refusal(onboarded, prospect, "Hello,\n\nI like it.", subject=f"For {written[0]}")
    assert subject == NAMED.format(listed) + CHANGE


@pytest.mark.parametrize(
    "text",
    [
        "Robin Sample leads it.", "Kim Berg, Sam Other and others lead it.",
        "Sam Berger and Kim Example lead it.", "A sample of my work is online.",
        "I met Sam. We talked about a sample.", "Same samples, simple examples.",
    ],
)  # fmt: skip
def test_text_that_names_nobody_who_is_listed(
    onboarded: TestClient, session: Session, text: str
) -> None:
    prospect = acme(onboarded, session, others=("Kim Berg", "Robin Sample"))
    assert refusal(onboarded, prospect, f"Hello,\n\n{text}") is None


@pytest.mark.parametrize("kind", KINDS)
def test_every_kind_of_prospect_on_every_step(
    onboarded: TestClient, session: Session, app_paths: AppPaths, kind: str
) -> None:
    allow_client_work(onboarded)
    people = [person("Sam Sample", "Engineer"), person("Kim Berg", "CEO")]
    import_one(onboarded, kind, company_item(kind, *people))
    prospect = newest(session, kind)
    # Approved, and exported once, before the entry.
    draft = draft_with(onboarded, prospect, "Hello,\n\nI heard that Samuel Sample leads it.")
    assert approve(onboarded, draft)[0] == 200
    assert export(onboarded, draft["id"]).status_code == 200
    do_not_contact(onboarded, session, "Sam Sample")
    refused = export(onboarded, draft["id"])
    expected = NAMED.format("Sam Sample") + CHANGE
    assert (refused.status_code, refused.json()["detail"]) == (409, expected)
    assert approve(onboarded, draft) == (409, expected)
    assert onboarded.post(f"{draft['url']}/discard").status_code == 200
    # A result of Claude is not even stored.
    run = start_run(onboarded, prospect, JOBS)
    body = "Hello,\n\nI heard that Mr. Sample, Sam leads your platform team. I like it.\n\nBest,"
    refused = paste(onboarded, run, result(run["task_id"], body=body))
    assert refused.status_code == 422
    assert NAMED.format("Sam Sample") + AGAIN in refused.json()["detail"]
    greeting = body.replace("Hello,", "Hello Samuel,").replace("Mr. Sample, Sam", "somebody")
    refused = paste(onboarded, run, result(run["task_id"], body=greeting))
    assert GREETED.format("Sam Sample") in refused.json()["detail"]
    assert session.scalars(sa.select(Draft).where(Draft.id != draft["id"])).all() == []


# --- only an initial is known ---------------------------------------------------------------


@pytest.mark.parametrize(
    ("listed", "text"),
    [
        ("A Young", "I would like to join a young team."),
        ("A. Young", "A young team is what I like."),
        ("I Will", "I will send you more."),
        ("M. Klein", "Das Team war klein. Mit Python kam ich weiter."),
        ("M Klein", "Das Projekt war Klein. Mit Python kam ich weiter."),
        ("M. Klein", "Ich wohne in M\u00fcnchen. Klein ist mein Team."),
        ("Sam Klein", "Das Team war klein. S. Berg hat es geleitet."),
    ],
)
def test_ordinary_words_are_no_name(listed: str, text: str) -> None:
    message = ListedInMessage([listed])
    assert message.named("Hello", f"Hello,\n\n{text}") is None
    names = ListedNames([listed], [listed], [])
    if "Klein " not in text and "Klein." not in text:
        assert names.removed_from(text) == text
    elsewhere = ListedNames([listed], [], [])
    assert elsewhere.removed_from(text) == text


@pytest.mark.parametrize(
    ("listed", "text"),
    [
        ("A Young", "A. Young leads the team."),
        ("A Young", "I heard of Anna Young."),
        ("A Young", "I heard of A Young."),
        ("M. Klein", "M. Klein leads the team."),
        ("M. Klein", "I heard of Klein, M."),
        ("M. Klein", "I heard of Dr. M. Klein."),
        ("M. Klein", "I heard of Klein, Dr. M."),
        ("M. Klein", "I heard of Mia Klein."),
        ("C. Klein", "I heard of Chr. Klein."),
        ("Sam Klein", "I heard of S. Klein."),
        ("Sam Klein", "I heard of S. B. Klein."),
        ("Sam Klein", "I heard of Klein, S."),
    ],
)
def test_initial_and_last_name_are_a_name(listed: str, text: str) -> None:
    assert ListedInMessage([listed]).named("Hello", f"Hello,\n\n{text}") == listed


def test_initial_and_last_name_in_a_task() -> None:
    names = ListedNames(["A Young"], ["A Young"], [])
    removed = names.removed_from("A Young, A. Young and a Young in a young team")
    assert removed == "(name removed), (name removed) and a (name removed) in a young team"
    assert names.named_in("people/a-young", in_path=True) == "A Young"
    for handle in ("@a-young", "https://example.org/a.young"):
        assert "young" not in names.removed_from(f"See {handle} for more")
    names = ListedNames(["M. Schmidtke"], ["M. Schmidtke"], [])
    assert names.removed_from("Ask @mschmidtke") == "Ask @(name removed)"
    elsewhere = ListedNames(["A Young"], [], [])
    assert elsewhere.removed_from("A Young and a Young") == "(name removed) and a Young"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize(
    ("local", "text"),
    [
        ("a.young", "I would like to join a young team."),
        ("m.klein", "Das Team war klein. Mit Python kam ich weiter."),
        ("get.in.touch", "I would be glad to get in touch."),
        ("work.with.us", "This is why I want to work with us all."),
    ],
)
def test_entry_on_an_address_like_ordinary_words(
    onboarded: TestClient, session: Session, app_paths: AppPaths, kind: str, local: str, text: str
) -> None:
    allow_client_work(onboarded)
    item = company_item(kind, person("Kim Berg", "CEO"), summary=text)
    import_one(onboarded, kind, item)
    prospect = newest(session, kind)
    do_not_contact(onboarded, session, "", f"{local}@acme.example.com")
    assert refusal(onboarded, prospect, f"Hello,\n\n{text}") is None
    assert text in shown(app_paths, start_run(onboarded, prospect, JOBS))


# --- the greeting ---------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["startup", "client", "job", "research"])
@pytest.mark.parametrize(
    "line",
    ["Dear Sam,", "Hello Samuel,", "Hi Sample,", "Dear Mr. Sample,", "Dear Professor Sample,",
     "hi sam", "Hello Sam and Kim,", "Guten Tag Herr Sample,", "Bonjour Sam,", "Sam,",
     "Dear Samantha,"],
)  # fmt: skip
def test_greeting_of_a_listed_person(
    onboarded: TestClient, session: Session, kind: str, line: str
) -> None:
    prospect = acme(onboarded, session, kind)
    found = refusal(onboarded, prospect, f"{line}\n\nI write to you about a job.")
    assert found == GREETED.format("Sam Sample") + GREET


@pytest.mark.parametrize(
    ("others", "line"),
    [
        (("Kim Berg",), "Dear Kim Berg,"), (("Kim Berg",), "Dear Kim,"),
        (("Kim Berg",), "Dear Acme Example team,"), (("Kim Berg",), "Dear Hiring Manager,"),
        (("Kim Berg",), "To whom it may concern,"), (("Kim Berg",), "Hello,"),
        (("Kim Berg",), "Sehr geehrte Damen und Herren,"), (("Kim Berg",), "Bonjour,"),
        # Somebody else has the name too, and is greeted.
        (("Robin Sample",), "Dear Robin Sample,"), (("Robin Sample",), "Dear Mr. Sample,"),
        (("Robin Sample",), "Dear Robin,"), (("Sam Berg",), "Dear Sam,"),
        (("Sam Berg",), "Dear Sam Berg,"),
    ],
)  # fmt: skip
def test_greeting_of_somebody_else(
    onboarded: TestClient, session: Session, others: tuple[str, ...], line: str
) -> None:
    prospect = acme(onboarded, session, others=others)
    assert refusal(onboarded, prospect, f"{line}\n\nI write to you about a job.") is None


def test_greeting_of_a_colleague_with_the_long_form(
    onboarded: TestClient, session: Session
) -> None:
    """Samuel Berg is greeted. "Sam" is not written there, so it can mean the listed Sam."""
    prospect = acme(onboarded, session, others=("Samuel Berg",))
    assert refusal(onboarded, prospect, "Dear Samuel,\n\nHello.") is None
    found = refusal(onboarded, prospect, "Dear Sam,\n\nHello.")
    assert found == GREETED.format("Sam Sample") + GREET


@pytest.mark.parametrize("listed", ["Will Sample", "May Sample", "Mark Sample", "Cher Example"])
def test_first_name_that_is_also_a_word(
    onboarded: TestClient, session: Session, listed: str
) -> None:
    prospect = acme(onboarded, session, listed=listed)
    first = listed.split()[0]
    for text in ("I will write in May. Mark my words.", "To whom it may concern,\n\nHello."):
        assert refusal(onboarded, prospect, text) is None
    found = refusal(onboarded, prospect, f"Hello {first},\n\nI write to you.")
    assert found == GREETED.format(listed) + GREET


def test_first_line_that_is_the_whole_message(onboarded: TestClient, session: Session) -> None:
    prospect = acme(onboarded, session)
    long = "I would like to work with you, because my work on databases fits what you do there"
    assert refusal(onboarded, prospect, f"{long}, and Sam told me so.") is None
    found = refusal(onboarded, prospect, f"Dear Sam, {long}.")
    assert found == GREETED.format("Sam Sample") + GREET


def test_greeting_of_a_professor_with_the_name_of_a_listed_one(
    onboarded: TestClient, session: Session
) -> None:
    prospect = make_professor(session)
    share_channel(session, prospect, ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL, OFFICE)
    add_person(session, prospect.organization, "Robin Berg", "Assistant", "https://x.example.org")
    session.commit()
    draft = write_to(onboarded, prospect, OFFICE).json()
    draft["url"] = f"/api/drafts/{draft['id']}"
    do_not_contact(onboarded, session, "Robin Berg")
    # The template greets Professor Sam Sample.
    assert approve(onboarded, draft) == (200, "approved")
    edit_draft(onboarded, draft["url"], body="Dear Professor Berg,\n\nHello.")
    assert approve(onboarded, draft) == (409, GREETED.format("Robin Berg") + GREET)


# --- the last name alone --------------------------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("word", ["Sample", "Samples", "SAMPLE", "Sample's"])
def test_last_name_alone_is_a_warning(
    onboarded: TestClient, session: Session, kind: str, word: str
) -> None:
    prospect = acme(onboarded, session, kind)
    sentence = f"I like the work of {word} team."
    draft = draft_with(onboarded, prospect, f"Hello,\n\n{sentence} More text.")
    shown_word = "Sample" if word == "Sample's" else word
    assert draft["warnings"] == [ALONE.format(shown_word, "Sam Sample", sentence)]
    assert approve(onboarded, draft, confirm=False) == (409, CONFIRM)
    assert approve(onboarded, draft) == (200, "approved")


@pytest.mark.parametrize(
    ("others", "text"),
    [
        (("Robin Sample",), "I like the work of Sample."),
        (("Kim Berg",), "Here is a sample of my work."),
        (("Kim Berg",), "Sam wrote about it."),
    ],
)
def test_last_name_that_is_no_warning(
    onboarded: TestClient, session: Session, others: tuple[str, ...], text: str
) -> None:
    prospect = acme(onboarded, session, others=others)
    assert draft_with(onboarded, prospect, f"Hello,\n\n{text}")["warnings"] == []


def test_organization_with_the_name_of_a_listed_person(
    onboarded: TestClient, session: Session
) -> None:
    prospect = acme(onboarded, session, listed="Sam Acme")
    draft = draft_with(onboarded, prospect, "Dear Acme Example team,\n\nAcme is great.")
    assert draft["warnings"] == [] and approve(onboarded, draft) == (200, "approved")


# --- a warning that nobody has seen ---------------------------------------------------------


@pytest.mark.parametrize("step", ["approve", "export"])
def test_warning_that_came_after_the_text(
    onboarded: TestClient, session: Session, step: str
) -> None:
    """The person was listed after the user read the text. The tick was for something else."""
    prospect = make_startup(session)
    text = "Hello,\n\nI like the work of Sample."
    draft = draft_with(onboarded, prospect, text)
    session.execute(sa.delete(Contact).where(Contact.full_name == "Robin Sample"))
    session.commit()
    assert draft["warnings"] == []
    if step == "export":
        assert approve(onboarded, draft) == (200, "approved")
    do_not_contact(onboarded, session, "Sam Sample")
    # It greets nobody, and "Sample" can now only be Sam.
    if step == "export":
        refused = export(onboarded, draft["id"])
        assert (refused.status_code, refused.json()["detail"]) == (409, NEW)
    else:
        assert approve(onboarded, draft) == (409, NEW)
    now = onboarded.get(draft["url"]).json()
    assert (now["status"], len(now["warnings"])) == ("draft", 1)
    assert now["updated_at"] != draft["updated_at"]  # so an open page has to load it again
    assert approve(onboarded, draft) == (200, "approved")
    assert export(onboarded, draft["id"]).status_code == 200


# --- the message says "change the text" -----------------------------------------------------


@pytest.mark.parametrize("kind", KINDS)
def test_changed_text_does_not_lead_to_a_letter_to_them(
    onboarded: TestClient, session: Session, kind: str
) -> None:
    allow_client_work(onboarded)
    import_one(onboarded, kind, company_item(kind, person("Sam Sample", "Engineer")))
    prospect = newest(session, kind)
    value = "samuel.sample@acme.example.com"
    add_channel(session, prospect.organization, ChannelType(SHARED), value)
    created = write_to(onboarded, prospect, value).json()
    draft = {**created, "url": f"/api/drafts/{created['id']}"}
    edit_draft(onboarded, draft["url"], body="Hello,\n\nI like your work.\n\nKind regards,")
    do_not_contact(onboarded, session, "Sam Sample")
    code, detail = approve(onboarded, draft)
    assert (code, detail) == (409, f"No draft for this channel: This can be Sam Sample, {LIST}.")


# --- what Claude gets to see ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("listed", "written"),
    [
        ("J\u00f6rg M\u00fcller", "Joerg Mueller"), ("Joerg Mueller", "J\u00f6rg M\u00fcller"),
        ("J\u00f6rg M\u00fcller", "Jorg Muller"), ("Jorg Muller", "J\u00f6rg M\u00fcller"),
        ("Dipl.-Kfm. Sam Sample, CFA", "Sam Sample"), ("Sample, Sam", "Sam Sample"),
        ("Sam Sample", "Sample, Sam"),
    ],
)  # fmt: skip
@pytest.mark.parametrize("kind", ["startup", "job"])
def test_task_names_nobody_in_another_spelling(
    onboarded: TestClient, session: Session, app_paths: AppPaths, kind: str, listed: str,
    written: str,
) -> None:  # fmt: skip
    item = company_item(kind, person(listed, "CTO"), summary=f"{written} leads the team at Acme.")
    import_one(onboarded, kind, item)
    prospect = newest(session, kind)
    do_not_contact(onboarded, session, listed)
    task = shown(app_paths, start_run(onboarded, prospect, JOBS))
    assert "(name removed) leads the team at Acme." in task


@pytest.mark.parametrize("kind", ["startup", "job"])
def test_task_does_not_name_whom_only_an_address_names(
    onboarded: TestClient, session: Session, app_paths: AppPaths, kind: str
) -> None:
    text = "Sam Sample leads the team. Robin Berg wrote Rust."
    import_one(onboarded, kind, company_item(kind, person("Robin Berg", "CEO"), summary=text))
    prospect = newest(session, kind)
    do_not_contact(onboarded, session, "", "sam.sample@acme.example.com")
    run = start_run(onboarded, prospect, JOBS)
    assert "(name removed) leads the team. Robin Berg wrote Rust." in shown(app_paths, run)
    body = "Hello,\n\nI heard that Sam Sample leads your platform team. I like it.\n\nBest,"
    refused = paste(onboarded, run, result(run["task_id"], body=body))
    assert refused.status_code == 422 and NAMED.format("Sam Sample") in refused.json()["detail"]
    greeted = "Hello Sam,\n\nI heard about your platform team. I like it very much.\n\nBest,"
    refused = paste(onboarded, run, result(run["task_id"], body=greeted))
    assert GREETED.format("Sam Sample") in refused.json()["detail"]
    assert prospect.kind == ProspectKind(kind)


# --- the reader itself ----------------------------------------------------------------------


@pytest.mark.parametrize(("one", "two"), [pair[:2] for pair in PAIRS])
def test_text_and_list_agree_on_who_is_who(one: str, two: str) -> None:
    """Whoever counts as listed under a name is found when a text writes that name."""
    for listed, name in ((one, two), (two, one)):
        message = ListedInMessage([listed], [] if can_be_listed_as(listed, name) else [name])
        found = message.named("Hello", f"I heard that {name} leads your team.")
        if can_be_listed_as(listed, name):
            assert found == listed or message.greeted(f"Dear {name},") == listed
        else:
            assert found is None


@pytest.mark.parametrize("unit", ["Sam ", "Sample ", "Sam Sample ", "S. ", "a", "Sample, ", "Sam-"])
def test_long_messages_stay_fast(unit: str) -> None:
    listed = ListedInMessage(["Sam Sample"] * 30, ["Robin Sample"] * 200, ["Acme Example GmbH"])
    body = (unit * 8000)[:8000]  # the longest message
    started = time.perf_counter()
    listed.named("Hello", body), listed.greeted(body), listed.warnings("Hello", body)
    assert time.perf_counter() - started < 10
