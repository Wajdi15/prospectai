"""The wording of messages without an advertised job, and the warnings about risky sentences."""

from __future__ import annotations

import time
from typing import Any

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import ChannelType, ProspectKind, SignalType, WantedPosition
from prospectai.db.models import Contact, Draft, Prospect
from prospectai.schemas.direct import DirectRequest, DirectSignal
from prospectai.services.contact_order import is_professor
from prospectai.services.direct_text import POSITION_LABELS, direct_template, text_warnings
from prospectai.services.drafts import DraftTarget, target, template_text
from prospectai.services.eligibility import EligibilityChecker
from prospectai.services.preferences import OutreachPreferences
from prospectai.services.profile_service import ProfileService
from prospectai.services.research_fields import FIELDS, field_terms
from prospectai.services.scoring import Terms
from tests.direct_data import (
    UNIVERSITY_DOMAIN,
    add_channel,
    add_person,
    add_prospect,
    make_professor,
    make_startup,
    share_channel,
)
from tests.research_data import approve_draft, edit_draft
from tests.test_claude_drafts import paste, result
from tests.test_direct_limits import (
    CTO,
    INFO,
    JOBS,
    OFFICE,
    PAGE,
    do_not_contact,
    professor_with_office,
    start_run,
    write_to,
)

CONFIRM = "Check the marked sentences and confirm that they are right before approving."
NAMES = (
    "This message names {}, who is on your do-not-contact list. "
    "Take the name out, save the text and approve it again."
)
NAMES_RESULT = (
    "This message names {}, who is on your do-not-contact list. "
    "Start a new run, or take the name out of the result and import it again."
)
STARTUP_SIGNALS = (SignalType.FUNDING, SignalType.LAUNCH, SignalType.GROWING_TEAM)
PROFESSOR_SIGNALS = (SignalType.PUBLICATION, SignalType.PROJECT)


def advertised(sentence: str) -> str:
    return f"This sentence says that a job is advertised: “{sentence}”. Keep it only if it is true."


def was_read(sentence: str) -> str:
    return f"This sentence says that you read something: “{sentence}”. Keep it only if it is true."


def look_up(session: Session, prospect: Prospect, value: str | None = None) -> DraftTarget:
    """What a draft for this address, or for the first channel of the prospect, starts from."""
    checker = EligibilityChecker(session, ProfileService(session).get(), OutreachPreferences())
    channels = checker.check(prospect).channels
    found = next(c for c in channels if value in (None, c.channel.value))
    return target(session, OutreachPreferences(), prospect.id, found.channel.id)


def set_signal(session: Session, prospect: Prospect, **values: Any) -> None:
    signal = {"type": SignalType.FUNDING, "title": "Acme Example grows", "year": utcnow().year}
    signal |= {"url": "https://news.example.org/acme", **values}
    prospect.opportunity.signal = DirectSignal(**signal).model_dump(mode="json")
    session.commit()


def set_request(
    session: Session, prospect: Prospect, position: WantedPosition, fields: tuple[str, ...] = ()
) -> None:
    request = DirectRequest(position=position, fields=list(fields))
    prospect.direct_request = request.model_dump(mode="json")
    session.commit()


def set_profile(session: Session, **values: Any) -> None:
    profile = ProfileService(session).get()
    assert profile is not None
    for name, value in values.items():
        setattr(profile, name, value)
    session.commit()


# --- the template ---------------------------------------------------------------------------

TEMPLATES = {
    WantedPosition.JUNIOR_JOB: (
        "Spontaneous application: Backend Engineer",
        "I am looking for a junior full-time position as Backend Engineer, and I am writing",
        "I am looking for a junior full-time software position, and",
    ),
    WantedPosition.ANY_SOFTWARE: (
        "Spontaneous application: Backend Engineer",
        "I am looking for a software role such as Backend Engineer, and I am writing",
        "I am looking for a software role, and",
    ),
    WantedPosition.INTERNSHIP: (
        "Internship request: Backend Engineer",
        "I am looking for an internship or graduate position as Backend Engineer, and I am writing",
        "I am looking for an internship or graduate position in software, and",
    ),
    WantedPosition.DOCTORATE: (
        "PhD inquiry: Quantum computing",
        "I am writing to ask about a doctorate in your group.",
        "PhD inquiry: Data Systems Group",
    ),
    WantedPosition.RESEARCH_JOB: (
        "Research position inquiry: Quantum computing",
        "I am writing to ask about a research position in your group.",
        "Research position inquiry: Data Systems Group",
    ),
    WantedPosition.RESEARCH_STAY: (
        "Research stay inquiry: Quantum computing",
        "I am writing to ask about a research stay or internship in your group.",
        "Research stay inquiry: Data Systems Group",
    ),
}
FOR_STARTUPS = (
    WantedPosition.JUNIOR_JOB,
    WantedPosition.ANY_SOFTWARE,
    WantedPosition.INTERNSHIP,
)


def make_for(session: Session, position: WantedPosition) -> Prospect:
    prospect = make_startup(session) if position in FOR_STARTUPS else make_professor(session)
    set_request(session, prospect, position, ("Quantum computing", "Fintech"))
    return prospect


@pytest.mark.parametrize("position", list(WantedPosition))
def test_template_per_position(
    onboarded: TestClient, session: Session, position: WantedPosition
) -> None:
    prospect = make_for(session, position)
    subject, body = direct_template(look_up(session, prospect))
    expected_subject, phrase, _ = TEMPLATES[position]
    assert subject == expected_subject and phrase in body
    startup = position in FOR_STARTUPS
    for signal in STARTUP_SIGNALS if startup else PROFESSOR_SIGNALS:
        set_signal(session, prospect, type=signal)
        found = look_up(session, prospect)
        assert text_warnings(*direct_template(found)) == []
        assert template_text(found) == direct_template(found)


@pytest.mark.parametrize("position", list(WantedPosition))
def test_template_without_role_or_field(
    onboarded: TestClient, session: Session, position: WantedPosition
) -> None:
    set_profile(session, target_roles=[])
    prospect = make_for(session, position)
    set_request(session, prospect, position)
    subject, body = direct_template(look_up(session, prospect))
    *_, without = TEMPLATES[position]
    if position in FOR_STARTUPS:
        assert subject == "Spontaneous application to Acme Example" and without in body
    else:
        assert subject == without
    assert text_warnings(subject, body) == []


def test_whole_text_for_a_startup(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    created = write_to(onboarded, prospect, CTO).json()
    assert created["subject"] == "Spontaneous application: Backend Engineer"
    assert created["warnings"] == []
    assert created["body"] == (
        "Dear Sam Sample,\n\n"
        "I saw on news.example.org the news “Acme Example raises a seed round”. I am looking for a "
        "junior full-time position as Backend Engineer, and I am writing although you may not have "
        "an opening right now. My background: Backend engineer. You work with Python and FastAPI, "
        "which I also use. My qualifications include MSc in Computer Science.\n\n"
        "I would be glad to tell you more and to hear whether this could be useful to you.\n\n"
        "Kind regards,"
    )


def test_whole_text_for_a_professor(onboarded: TestClient, session: Session) -> None:
    prospect = make_professor(session)
    prospect.opportunity.description = "The group writes its query planner in Python."
    session.commit()
    assert direct_template(look_up(session, prospect)) == (
        "PhD inquiry: Data and databases",
        "Dear Professor Sam Sample,\n\n"
        "I am writing to ask about a doctorate in your group. I saw the publication “Query "
        f"planning for shared databases” ({utcnow().year}) on cs.example.edu. My background: "
        "Backend engineer. You work with Python, which I also use. My qualifications include "
        "MSc in Computer Science.\n\n"
        "Would you have, or expect, a place that could fit my background?\n\n"
        "Kind regards,",
    )
    set_signal(session, prospect, type=SignalType.PROJECT, title="Shared Plans", year=2026)
    body = direct_template(look_up(session, prospect))[1]
    assert "I saw the project “Shared Plans” (2026) on news.example.org." in body


@pytest.mark.parametrize("position", list(WantedPosition))
def test_template_names_no_job_and_no_attachment(
    onboarded: TestClient, session: Session, position: WantedPosition
) -> None:
    subject, body = direct_template(look_up(session, make_for(session, position)))
    text = f"{subject}\n{body}".casefold()
    for word in (
        "attach",
        "résumé",
        "resume",
        " cv",
        "posting",
        "advert",
        "vacancy",
        "apply",
        "read",
    ):
        assert word not in text


def test_growing_team_sentence(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    set_signal(session, prospect, type=SignalType.GROWING_TEAM, title="Join us")
    body = direct_template(look_up(session, prospect))[1]
    assert "I saw on news.example.org that your team is growing. I am looking" in body
    assert "Join us" not in body


def test_quoted_title_is_cleaned(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    cases = [
        ("  Acme\n Example\u00a0 grows ", "the news “Acme Example grows”."),
        ("Acme calls it “the next step”", "the news “Acme calls it the next step”."),
        ('„Acme" «grows»', "the news “Acme grows”."),
        ("Acme grows: https://evil.example.net/x?y=1", "the news “Acme grows”."),
        ("Acme grows, see evil.example.net/x now", "the news “Acme grows, see now”."),
        ("Write to kim@example.com, Acme grows", "the news “Write to Acme grows”."),
        ("Booking.example raises 3.5/4 of its goal", "“Booking.example raises 3.5/4 of its goal”"),
        ("Acme\u202e gr\u00adows\u200b", "the news “Acme grows”."),
        ("Acme grows Evil.example.net/login", "the news “Acme grows”."),
        ("Acme grows EXAMPLE.NET/apply", "the news “Acme grows”."),
        ("Acme grows WWW.evil.example.net", "the news “Acme grows”."),
        ("Acme grows example.net:8080/x", "the news “Acme grows”."),
        ("Acme grows example.net:8080", "the news “Acme grows”."),
        ("Acme grows example.net?x=1", "the news “Acme grows”."),
        ("Acme grows example.net#x", "the news “Acme grows”."),
        ("Acme grows example.net/", "the news “Acme grows”."),
        ("Acme grows bücher.example/x", "the news “Acme grows”."),
        ("Acme grows bu\u0308cher.example/x", "the news “Acme grows”."),
        ("Acme grows example.net\\x", "the news “Acme grows”."),
        ("Acme grows //example.net/x", "the news “Acme grows”."),
        ("Acme (evil.example.net/x) grows", "the news “Acme grows”."),
        ("Acme buys Booking.com", "the news “Acme buys Booking.com”."),
        ("Who owns Booking.com? Acme", "the news “Who owns Booking.com? Acme”."),
        ("Acme moves to Node.js/React", "the news “Acme moves to Node.js/React”."),
        ("Acme raises a seed round.", "the news “Acme raises a seed round”."),
        ("And then...", "the news “And then...”."),
        ("x" * 160, f"“{'x' * 160}”"),
        ("x" * 161, f"“{'x' * 159}…”"),
    ]
    for title, shown in cases:
        set_signal(session, prospect, title=title)
        body = direct_template(look_up(session, prospect))[1]
        assert shown in body
        assert "://" not in body and "@" not in body


def test_title_that_is_only_a_link_is_left_out(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    set_signal(session, prospect, title="https://news.example.org/acme")
    body = direct_template(look_up(session, prospect))[1]
    assert body.startswith("Dear Sam Sample,\n\nI am looking for")


def test_unusable_signal_url_names_no_domain(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    url = "https://\u092e\u0930\u093e\u0920\u0940.example.org/"  # with signs that are no letters
    set_signal(session, prospect, url=url)
    body = direct_template(look_up(session, prospect))[1]
    assert "I saw the news “Acme Example grows”." in body
    set_signal(session, prospect, url=url, type=SignalType.GROWING_TEAM)
    assert "I saw that your team is growing." in direct_template(look_up(session, prospect))[1]
    # Without a web address there is no source, so the sign is not mentioned at all.
    for url in ("not a url", "https://[broken", "x:y", "https://a b.example.com/"):
        prospect.opportunity.signal = {**prospect.opportunity.signal, "url": url}
        session.commit()
        assert "I saw" not in direct_template(look_up(session, prospect))[1]


def test_title_with_a_risky_phrase_is_a_quote(onboarded: TestClient, session: Session) -> None:
    """The user says neither: the words are the title of somebody else's text."""
    prospect = make_startup(session)
    for title in ("Is your job posting dead? What I read this year", "As advertised", "I read"):
        set_signal(session, prospect, title=title)
        assert text_warnings(*direct_template(look_up(session, prospect))) == []


def test_missing_profile_facts_are_left_out(onboarded: TestClient, session: Session) -> None:
    set_profile(session, headline=None, skills=[], qualifications=[], target_roles=[])
    prospect = make_startup(session)
    prospect.opportunity.signal = None
    prospect.direct_request = None
    session.commit()
    assert direct_template(look_up(session, prospect)) == (
        "Spontaneous application to Acme Example",
        "Dear Sam Sample,\n\n"
        "I am looking for a position, and I am writing although you may not have an opening right "
        "now.\n\n"
        "I would be glad to tell you more and to hear whether this could be useful to you.\n\n"
        "Kind regards,",
    )
    prospect = make_professor(session)
    prospect.opportunity.signal = {"type": "publication"}  # not readable
    prospect.direct_request = {"position": "king"}
    session.commit()
    subject, body = direct_template(look_up(session, prospect))
    assert subject == "Research inquiry: Data Systems Group"
    assert "I am writing to ask about a place in your group.\n\nWould you have" in body


def test_skills_that_are_ordinary_words_are_not_claimed(
    onboarded: TestClient, session: Session
) -> None:
    """ "You work with React" would be made up when the site only helps hospitals to react."""
    prospect = make_startup(session, description=None)
    ordinary = [
        (
            ["Go", "R", "C", "Swift", "Rust"],
            "After its Series C, Acme Example grows its R&D and go-to-market teams swiftly.",
        ),
        (["Swift"], "It was founded by Kim Swift Example."),
        (["React", "react"], "Helps hospitals react faster to emergencies."),
        (["Excel", "excel"], "The teams excel at planning."),
        (["Access"], "Access to care for everyone. Patients get access within a day."),
        (["Vue"], "Une vue d'ensemble de tous les patients."),
        (["Make", "Less", "Word", "Unity", "Helm"], "Make more of less, spread the word in unity."),
        (["Julia"], "It was founded by Julia Example."),
    ]
    for skills, description in ordinary:
        set_profile(session, skills=skills)
        prospect.opportunity.description = description
        session.commit()
        assert "You work with" not in direct_template(look_up(session, prospect))[1], skills
    # A headline may write every word with a capital.
    set_profile(session, skills=["React"])
    prospect.opportunity.title = "Acme Example Helps Hospitals React Faster"
    session.commit()
    assert "You work with" not in direct_template(look_up(session, prospect))[1]


def test_skills_in_their_own_spelling_are_named(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session, description=None)
    named = [
        (["React"], "React to changes quickly. The web app is built with React.", "React"),
        (["Access"], "Access to care. The old data is in Access.", "Access"),
        (["react", "python"], "Stack: React, Python.", "react and python"),
        (["FastAPI", "SQL"], "FastAPI serves the data. SQL is everywhere.", "FastAPI and SQL"),
        (["Machine Learning", "Node.js"], "Uses machine learning and node.js.", None),
        (["pandas"], "The reports are made with pandas.", "pandas"),
    ]
    for skills, description, shown in named:
        set_profile(session, skills=skills)
        prospect.opportunity.description = description
        session.commit()
        sentence = f"You work with {shown or ' and '.join(skills)}, which I also use."
        assert sentence in direct_template(look_up(session, prospect))[1]


def test_experience_is_not_a_qualification(onboarded: TestClient, session: Session) -> None:
    items = [
        ("experience", "5 years at Example Labs"),
        ("education", "MSc"),
        ("language", "French"),
    ]
    set_profile(session, qualifications=[{"kind": k, "text": t} for k, t in items])
    body = direct_template(look_up(session, make_startup(session)))[1]
    assert "My qualifications include MSc and French." in body


# --- the greeting ---------------------------------------------------------------------------


def first_line(client: TestClient, prospect: Prospect, value: str) -> str:
    response = write_to(client, prospect, value)
    assert response.status_code == 201, response.text
    draft = response.json()
    assert client.post(f"/api/drafts/{draft['id']}/discard").status_code == 200
    return draft["body"].splitlines()[0]


def test_greets_the_head_at_a_shared_address(onboarded: TestClient, session: Session) -> None:
    prospect = make_startup(session)
    for value in (CTO, JOBS, INFO, PAGE):
        assert first_line(onboarded, prospect, value) == "Dear Sam Sample,"
    do_not_contact(onboarded, session, "Sam Sample")
    assert first_line(onboarded, prospect, JOBS) == "Dear Robin Sample,"
    do_not_contact(onboarded, session, "Robin Sample")
    assert first_line(onboarded, prospect, JOBS) == "Dear Acme Example team,"


def test_greets_the_professor_at_the_office(onboarded: TestClient, session: Session) -> None:
    prospect = professor_with_office(session)
    assert first_line(onboarded, prospect, OFFICE) == "Dear Professor Sam Sample,"


def test_no_gender_and_no_guessed_title(onboarded: TestClient, session: Session) -> None:
    prospect = make_professor(session)
    person = session.scalars(sa.select(Contact)).one()
    cases = [
        ("Professor of Computer Science", True),
        ("Prof. Dr.", True),
        ("Univ.-Prof. Dr.-Ing.", True),
        ("Associate Professor", True),
        ("Professeure des universités", True),
        ("Group Leader, Professor of Robotics", True),
        ("Group Leader", False),
        ("Principal Investigator", False),
        ("Juniorprofessor", False),  # not the word "Professor"
        ("Group Leader, Chair of Prof. Sample", False),
        ("Group Leader, Professional Services", False),
    ]
    for role, professor in cases:
        person.role_title = role
        session.commit()
        body = direct_template(look_up(session, prospect))[1]
        assert body.startswith(f"Dear {'Professor ' if professor else ''}Sam Sample,\n"), role


def test_title_in_the_name_is_not_repeated(onboarded: TestClient, session: Session) -> None:
    prospect = make_professor(session, name="Prof. Dr. Sam Sample")
    body = direct_template(look_up(session, prospect))[1]
    assert body.startswith("Dear Prof. Dr. Sam Sample,\n")


def test_somebody_elses_professor(onboarded: TestClient, session: Session) -> None:
    prospect = make_professor(session)
    role = "Secretary to Prof. Sample"
    secretary = add_person(session, prospect.organization, "Kim Example", role, "https://x.example")
    own = f"kim.example@{UNIVERSITY_DOMAIN}"
    add_channel(session, secretary, ChannelType.PUBLISHED_PROFESSIONAL_EMAIL, own)
    assert first_line(onboarded, prospect, own) == "Dear Kim Example,"
    assert not is_professor(role) and not is_professor(None)


def test_other_prospects_are_greeted_as_before(onboarded: TestClient, session: Session) -> None:
    organization = make_startup(session).organization
    for kind, shared in (
        (ProspectKind.JOB, "Dear Hiring Manager,"),
        (ProspectKind.RESEARCH, "Dear Acme Example team,"),
    ):
        prospect = add_prospect(session, organization, kind, "Engineer", f"https://{kind}.example")
        assert first_line(onboarded, prospect, JOBS) == shared
        assert first_line(onboarded, prospect, CTO) == "Dear Sam Sample,"


# --- warnings -------------------------------------------------------------------------------

ADVERTISED = [
    # English
    "I am writing about your job posting.",
    "I saw your job ad on your website.",
    "I saw your job advert.",
    "Your advertisement caught my eye.",
    "Thank you for your recent job advertisement.",
    "I am interested in your vacancy.",
    "Your vacancies look interesting.",
    "Your ad describes my skills.",
    "I saw your Senior Backend Engineer job posting.",
    "Is one of your open positions right for me?",
    "The job posting mentions Python.",
    "I am applying for the advertised position.",
    "I like the advertised PhD position.",
    "I like the advertised post.",
    "Are the advertised roles still open?",
    "The job you have posted fits me.",
    "The job you posted fits me.",
    "The role you're advertising fits me.",
    "The role you\u2019re currently advertising fits me.",
    "The position that you recently advertised fits me.",
    "The position as Backend Engineer that you advertised fits me.",
    "The position advertised on your website fits me.",
    "I saw that you are advertising a position in Berlin.",
    "I bring the skills as advertised.",
    "YOUR JOB POSTING mentions Python.",
    "I like the role of Backend Engineer you posted.",
    "I like the role of Backend Engineer that you have published.",
    "I like the position of Backend Engineer advertised on your website.",
    "I like the position for a Backend Engineer in Berlin posted on your website.",
    "I like the position of Backend Engineer published on your website.",
    "Your company's vacancy fits me.",
    "Your group's latest ad fits me.",
    "Your opening for a Backend Engineer fits me.",
    "I saw your opening.",
    "Your current openings fit me.",
    "I like the position (Backend Engineer) you advertised.",
    "I like the vacant position in your lab.",
    "Your call for applications fits me.",
    "I like the role of Data Engineer that your team listed in May.",
    "I like the role of Product Manager you posted.",
    "The position as Data Platform Engineer that you advertised fits me.",
    "The position as Data Quality Engineer that you advertised fits me.",
    "The position as Product Security Engineer that you advertised fits me.",
    "The position as Project Coordinator that you advertised fits me.",
    "I like the role of Data Platform Engineer posted on your website.",
    "I like the role of Data Quality Engineer posted on your website.",
    "I like the role of Product Security Engineer posted on your website.",
    "I like the role of Project Coordinator posted on your website.",
    "I like the role of Project Coordinator that you published.",
    "I like the role of Data Platform Engineer listed on your website.",
    "Acme Example's vacancy fits me.",
    "I saw your job\nposting.",
    "I saw your\u00a0job \r\n  posting.",
    "I saw your job\u2011posting.",
    # French
    "J'ai vu votre annonce.",
    "Votre récente annonce m'intéresse.",
    "Je réponds à votre offre d'emploi.",
    "Je réponds à votre offre d\u2019emploi.",
    "Je réponds à votre offre\nd\u2019emploi.",
    "Vos offres d'emploi m'intéressent.",
    "Votre offre de stage m'intéresse.",
    "Le poste publié sur votre site m'intéresse.",
    "Les postes récemment publiés m'intéressent.",
    "Le poste que vous avez publié m'intéresse.",
    "Le poste que vous avez publie\u0301 m'intéresse.",  # accent as a character of its own
    "L'offre d'emploi que vous avez publiée m'intéresse.",
    "Je postule au poste de développeur publié sur votre site.",
    "Je postule au poste de développeur que vous avez publié.",
    "Le poste de développeur est publié sur votre site.",
    "J'ai vu l'annonce publiée sur votre site.",
    "J'ai vu l'annonce sur votre site.",
    "Suite à la publication de votre offre, je vous écris.",
    "Les offres d'emploi que vous avez mises en ligne m'intéressent.",
    "Le poste de développeur mis en ligne sur votre site me plaît.",
    "Le stage de fin d'études proposé sur votre site m'intéresse.",
    "Si le poste publié sur votre site est encore libre, je postule.",
    "Si le poste de développeur publié sur votre site est encore libre, je postule.",
    "Votre appel à candidatures m'intéresse.",
    "Je postule au stage de recherche que votre équipe propose.",
    "Vous avez récemment publié un poste de développeur.",
    "Votre offre pour le poste de développeur m'intéresse.",
    # German
    "Ich habe Ihre Stellenanzeige gesehen.",
    "In Ihrer Stellenanzeige steht Python.",
    "Ihre aktuelle Stellenausschreibung passt zu mir.",
    "Ihre Stellenausschreibungen passen zu mir.",
    "Ich beziehe mich auf deine Stellenanzeige.",
    "Ich beziehe mich auf eure Stellenanzeige.",
    "Ich bewerbe mich auf Ihre Ausschreibung.",
    "Die ausgeschriebene Stelle passt zu mir.",
    "Ich interessiere mich für die ausgeschriebenen Stellen.",
    "Ich interessiere mich für die ausgeschriebene Promotionsstelle.",
    "Die Stelle, die Sie auf Ihrer Website ausgeschrieben haben, passt zu mir.",
    "Ich habe gesehen, dass Sie eine Stelle ausgeschrieben haben.",
    "Die Stelle ist auf Ihrer Website ausgeschrieben.",
    "Die Stelle als Entwickler, die Sie ausgeschrieben haben, passt zu mir.",
    "Stellen, die Sie ausgeschrieben haben, passen zu mir.",
    "Die Rolle, die Sie ausgeschrieben haben, passt zu mir.",
    "Sie haben eine Rolle als Entwickler ausgeschrieben.",
    "Die Position, die Sie veröffentlicht haben, passt zu mir.",
    # Not in doubt, although the sentence has a condition.
    "Ich melde mich, falls die Stelle, die Sie ausgeschrieben haben, noch frei ist.",
    "Falls die Stelle als Entwickler, die Sie ausgeschrieben haben, noch frei ist, komme ich.",
    "Falls es passt, die Stelle ist auf Ihrer Website ausgeschrieben.",
    "Wenn die ausgeschriebene Stelle noch frei ist, komme ich gern.",
    "Wie auf Ihrer Website ausgeschrieben, suchen Sie Entwickler.",
    "Ihre offene Stelle als Entwickler passt zu mir.",
    "Die Stelle wurde letzte Woche veröffentlicht.",
    "Sie haben eine Promotionsstelle im Bereich Datenbanken ausgeschrieben.",
    "Ich habe gesehen, dass Sie eine Stelle für Entwickler ausgeschrieben haben.",
]
READ = [
    # English
    "I read your paper.",
    "I have read your paper.",
    "I've read your paper.",
    "I\u2019ve read your paper.",
    "I\u02bcve just read your paper.",
    "I`ve read your paper.",
    "I recently read about your group.",
    "I have carefully read your work.",
    "I have with great interest read your work.",
    "I've\nread your paper.",
    "Your paper, which I read last week, is great.",
    "I enjoyed reading about your group.",
    "I really enjoyed reading your paper.",
    "After reading your paper, I am curious.",
    "Reading your paper made me curious.",
    "Reading your recent paper made me curious.",
    "Having read your work, I am curious.",
    "I had the chance to read your thesis.",
    "I very much enjoyed reading your thesis.",
    "After reading this paper, I have a question.",
    "Having read this paper, I have a question.",
    "Reading this paper made me curious.",
    "After reading these papers, I have a question.",
    "I re-read your thesis.",
    "I just finished your book.",
    "I studied your article closely.",
    "I went through your paper last week.",
    "Having carefully read your work, I am curious.",
    # French
    "J'ai lu votre article.",
    "J\u2019ai lu votre article.",
    "J'ai récemment lu votre article.",
    "J'ai lu avec intérêt votre article.",
    "Votre publication, que j'ai lue hier, est claire.",
    "J'ai eu le plaisir de lire votre article.",
    "Je viens de lire votre article.",
    "À la lecture de votre article, une question se pose.",
    "A la lecture de votre article, une question se pose.",
    "En lisant votre article, une question se pose.",
    "J'ai étudié votre article.",
    "J'ai parcouru vos travaux.",
    "Je relis souvent vos articles.",
    "La lecture de votre article m'a convaincu.",
    "Ayant lu votre article, j'ai une question.",
    "Après avoir enfin lu votre article, j'ai une question.",
    "Après la lecture de cet article, j'ai une question.",
    "Après avoir lu votre article, j'ai une question.",
    # German
    "Ich habe Ihren Artikel gelesen.",
    "Ihren Artikel habe ich mit Interesse gelesen.",
    "Ich habe Ihren Artikel\nmit großem Interesse gelesen.",
    "Ihr Artikel, den ich gelesen habe, ist klar.",
    "Ich habe „Is SQL dead? A study“ gelesen.",
    "Ich habe den Artikel von Prof. Sample gelesen.",
    "Ich habe den Artikel von Example et al. (2026) gelesen.",
    "Ich habe Ihren Artikel vom 3. Mai 2026 gelesen.",
    "Ich habe Ihren Artikel vom 13. März gelesen.",
    "Ich habe Ihren Beitrag zur 12. Konferenz gelesen.",
    "Ich habe Ihre Arbeit inkl. Anhang gelesen.",
    "Ich habe Kap. 3 und Abschn. 4 gelesen.",
    "Ich habe Bericht Nr. 5 gelesen.",
    "Ich habe die Arbeit von Dr. Example gelesen.",
    "Ich habe Ihren Artikel (Example Conf. 2026) gelesen.",
    "Durch das Lesen Ihres Artikels kam ich auf die Idee.",
    "Ich lese gerade Ihr Buch.",
    "Die Lektüre Ihres Artikels hat mich überzeugt.",
    "Nach der Lektüre dieser Arbeit habe ich eine Frage.",
    "Beim Lesen Ihres Artikels kam eine Frage auf.",
    "Beim Lesen Ihrer Arbeit kam eine Frage auf.",
]
WARNING_CASES = [(text, advertised) for text in ADVERTISED] + [(text, was_read) for text in READ]


@pytest.mark.parametrize(("text", "expected"), WARNING_CASES)
def test_warnings(text: str, expected: Any) -> None:
    sentence = " ".join(text.split()).replace("e\u0301", "é")
    assert text_warnings("Hello", text) == [expected(sentence)]
    # In the middle of a message, and also in the subject.
    message = f"Dear Sam Sample,\n\nThank you. {text} I would like to talk.\n\nKind regards,"
    assert text_warnings("Hello", message) == [expected(sentence)]
    assert text_warnings(text, "Hello.") == [expected(sentence)]


@pytest.mark.parametrize(
    "text",
    [
        "Please ask your administrator.",
        "I like your ad hoc queries and your adventurous team.",
        "I wrote a plugin for your open source job scheduler.",
        "You may not have an opening right now.",
        "I am writing without an advertised opening.",
        "I know this is an unadvertised role.",
        "I am looking for a non-advertised position.",
        "I am looking for a role and saw that you announced a seed round.",
        "I saw the post you published about databases.",
        "I am ready to learn, and I already use Python.",
        "I can read and write German.",
        "I build tools for reading groups and for thread pools.",
        "Your approach spread quickly. We read a lot.",
        "I hope you enjoyed reading this.",
        "I hope that after reading this you want to talk.",
        "After reading this, you may have questions.",
        "After reading this message, you may have questions.",
        "After reading my application, you may have questions.",
        "Thank you for reading this email about my work.",
        "Having read this letter, you may have questions.",
        "Thank you for reading my message.",
        "I am looking for a position that is not advertised.",
        "I am interested in the role of indexes in the work you published.",
        "I am looking for a role, and your team announced a seed round.",
        "I built a job queue posted on a code site.",
        "Please write to me if you have an opening for an intern.",
        "Please write to me if there is an opening.",
        "Please keep my resume until you have an opening.",
        "I did not find the right position on your careers page, so I am writing directly.",
        "During my last internship, posted in Lisbon, I built an API.",
        "I parse the logs and read them into PostgreSQL.",
        "Your work on access roles and the tools you published help me.",
        "The project plays a key role in the system your group published.",
        "There is a role for databases in the tools you listed.",
        "Your ads platform is impressive.",
        "I led the job listing feature of a web shop.",
        "I saw your opening speech.",
        "J'ai vu votre annonce de levée de fonds.",
        "J'ai vu l'annonce concernant votre produit.",
        "Votre offre logicielle m'intéresse.",
        "Je cherche un poste et j'ai vu que vous avez annoncé un nouveau produit.",
        "Je vous écris même si aucun poste de développeur n'est publié.",
        "Dès qu'un poste est publié, je postule.",
        "Écrivez-moi si un poste de développeur est publié sur votre site.",
        "J'ai fait un stage dans une équipe qui a publié des articles.",
        "Après lecture de mon CV, vous en saurez plus.",
        "J'ai plus de deux ans d'expérience et je lis l'allemand.",
        "Ich habe viel gelernt.",
        "Ich habe viel gelernt. Ihre Artikel werden gern gelesen.",
        "Ich schreibe, obwohl Sie keine Stelle ausgeschrieben haben.",
        "Ich schreibe, obwohl derzeit keine Stelle ausgeschrieben ist.",
        "Ich weiß, dass keine Stelle als Entwickler auf Ihrer Website ausgeschrieben ist.",
        "In Ihrer Position haben Sie viel veröffentlicht.",
        "In Ihrer letzten Stelle haben Sie drei Artikel veröffentlicht.",
        "Sie haben das auch an anderer Stelle veröffentlicht.",
        "Ich habe während der Promotion einen Artikel veröffentlicht.",
        "Ich habe ein Praktikum gemacht und den Code veröffentlicht.",
        "Bitte melden Sie sich, sobald bei Ihnen eine Stelle ausgeschrieben wird.",
        "Falls in Zukunft eine Stelle ausgeschrieben wird, freue ich mich über eine Nachricht.",
        "Sollte eine Stelle ausgeschrieben werden, bewerbe ich mich gern.",
        "Ich weiß nicht, ob derzeit eine Stelle ausgeschrieben ist.",
        "Falls Sie eine Stelle ausgeschrieben haben, bewerbe ich mich gern.",
        "Wenn im Herbst eine Stelle veröffentlicht wird, bewerbe ich mich.",
        "Ich freue mich, sofern eine Rolle ausgeschrieben wird.",
        "Nach der Lektüre dieser Nachricht wissen Sie mehr.",
        "Ich weiß nicht, ob eine Stelle ausgeschrieben ist.",
        "Die Stelle ist noch nicht ausgeschrieben.",
        "Die Rolle von Indizes in der Arbeit, die Sie veröffentlicht haben, ist klar.",
        "Ich habe seit 2026. Ihr Buch wird gelesen.",
        "Ihre Stelle im Markt und Ihre Anzeigetafel gefallen mir.",
        "I saw the publication “After reading your job posting” on example.org.",
    ],
)
def test_harmless_sentences(text: str) -> None:
    assert text_warnings("Hello", text) == []


def test_claim_between_two_quotations() -> None:
    first, second = "Planning for shared data", "Fair queries for all"
    for left, right in ("“”", "„“", "«»", "»«", '""'):
        sentence = f"{left}{first}{right} and your vacancy and {left}{second}{right} are great."
        assert text_warnings("", sentence) == [advertised(sentence)], left
        # A quotation alone is not a claim, and it does not end the sentence.
        assert text_warnings("", f"I saw {left}Is your job posting dead? A study{right}.") == []
    spaced = (
        "«\u00a0Des données partagées\u00a0» et votre annonce et "
        "«\u00a0Des requêtes pour tous\u00a0»"
    )
    assert text_warnings("", spaced) == [advertised(spaced.replace("\u00a0", " "))]
    long = f"»{'x ' * 200}y« and your vacancy and »{second}« are great."
    assert len(text_warnings("", long)) == 1


@pytest.mark.parametrize(
    "text",
    [
        "I refer to your “vacancy”.",
        "I saw your “job posting” online.",
        'I saw your "job posting" online.',
        "Je réponds à votre « annonce ».",
        "Ich antworte auf Ihre »Stellenanzeige«.",
        "I saw the “Backend Engineer” position you posted.",
        "I saw your “Junior Backend Engineer in Berlin” job posting.",
    ],
)
def test_short_quotation_does_not_hide_a_claim(text: str) -> None:
    assert text_warnings("", text) == [advertised(text)]


def test_each_sentence_once_per_kind_in_text_order() -> None:
    both = "I read your job posting, and I read your paper."
    body = (
        "Dear Sam Sample\n\n"
        f"I've read your paper. {both}\nYour ad is short; your vacancy is not.\n\n{both}"
    )
    assert text_warnings("Your vacancy", body) == [
        advertised("Your vacancy"),
        was_read("Dear Sam Sample I've read your paper."),
        advertised(both),
        was_read(both),
        advertised("Your ad is short; your vacancy is not."),
    ]


def test_long_sentence_is_cut_around_the_phrase() -> None:
    start = f"I read {'many ' * 60}papers."
    assert text_warnings("", start) == [was_read(f"{start[:199].rstrip()}…")]
    late = f"{'Well, ' * 60}I read your paper."
    assert text_warnings("", late) == [was_read("…I read your paper.")]
    middle = f"{'Well, ' * 60}{start}"
    shown = text_warnings("", middle)[0].split("“")[1].split("”")[0]
    assert shown.startswith("…I read many") and shown.endswith("…") and len(shown) <= 200


@pytest.mark.parametrize(
    "unit",
    [
        "habe ",
        "your ",
        "I ",
        "a. ",
        "“",
        '"a ',
        "die Stelle, die ",
        "ausgeschriebene ",
        "x",
        " \n",
        "the role of ",
        "le poste de ",
        "die Stelle ",
        "«a ",
        "»a ",
        "(a. A ",
        "zur 3. A ",
        "my cv ",
        "attached ",
        "I attached a ",
        "With this email I send ",
        "Mit dieser E-Mail sende ich ",
        "I will be happy to attach my thesis as ",
        "find the ",
        "mon CV est ",
        "ich habe meinen Lebenslauf ",
        "im Anhang ",
        "lebenslauf",
    ],
)
def test_long_text_stays_fast(unit: str) -> None:
    body = "I " + (unit * 8000)[:7990] + " x"
    started = time.perf_counter()
    text_warnings("Hello", body, has_file=False)
    assert time.perf_counter() - started < 2


def attached(sentence: str) -> str:
    return (
        f"This sentence says that something is attached: “{sentence}”. This message goes out "
        "without a file. Keep it only if you add one yourself."
    )


ATTACHED = [
    "My résumé is attached.",
    "My resume is attached to this email.",
    "My CV, with two projects, is attached.",
    "Please find my CV attached.",
    "Please find attached my résumé.",
    "Please find attached some information about me.",
    "Please see attached.",
    "You can find my résumé attached.",
    "I have attached my résumé.",
    "I've also attached a one-page PDF of my CV.",
    "I attached it for you.",
    "I attach my CV.",
    "I am attaching my CV and my transcripts.",
    "I am sending you my CV, which I have attached.",
    "Attached is my résumé.",
    "Attached you will find my CV.",
    "Attached: my CV.",
    "The attached résumé shows my projects.",
    "My attached CV has the details.",
    "As you can see in the attached file, I like databases.",
    "Everything is in the attachment.",
    "See the attachments for details.",
    "I would like to send you my CV as an attachment.",
    "I enclose my CV.",
    "Enclosed is a copy of my diploma.",
    "Please find enclosed my application documents.",
    "If you want to know more, my résumé is attached.",
    "Attachment: CV",
    "I included my CV with this email.",
    "My CV comes with this message.",
    "My CV and my transcripts are both attached for your convenience.",
    "I am sending my CV as a PDF attachment.",
    "My CV (attached) has more.",
    "CV attached",
    "Mon CV est en pièce jointe.",
    "Vous trouverez mon CV ci-joint.",
    "Vous trouverez ci-joint mon CV.",
    "Veuillez trouver ci-jointe ma lettre.",
    "Les documents ci-joints donnent plus de détails.",
    "Vous trouverez mon CV en annexe.",
    "Vous trouverez mon CV dans la pièce jointe.",
    "Mon CV est joint à ce message.",
    "Mon CV est en PJ.",
    "Je joins mon CV à ce message.",
    "Je vous joins également mon dossier.",
    "J'ai joint mon CV.",
    "Je me permets de vous envoyer mon CV en pièce jointe.",
    "Le CV joint présente mes projets.",
    "Je vous envoie mon CV, que j'ai joint.",
    "Si vous voulez en savoir plus, mon CV est ci-joint.",
    "Je vous ai joint mon CV.",
    "Mon CV est en pièce-jointe.",
    "Pièce jointe : CV",
    "Mein Lebenslauf ist im Anhang.",
    "Im Anhang finden Sie meinen Lebenslauf.",
    "Meinen Lebenslauf finden Sie im Anhang dieser E-Mail.",
    "Anbei mein Lebenslauf.",
    "Anbei sende ich Ihnen meine Unterlagen.",
    "Ich habe meinen Lebenslauf angehängt.",
    "Ich habe Ihnen meinen Lebenslauf und zwei Zeugnisse beigefügt.",
    "Mein Lebenslauf ist beigefuegt.",
    "Ich füge meinen Lebenslauf bei.",
    "Meinen Lebenslauf hänge ich an.",
    "Der angehängte Lebenslauf zeigt meine Projekte.",
    "In der Anlage finden Sie meine Bewerbungsunterlagen.",
    "Mehr steht in meinem beiliegenden Lebenslauf.",
    "Weitere Details: siehe Anhang.",
    "Ich sende Ihnen meinen Lebenslauf als Anhang.",
    "Falls Sie mehr wissen möchten, ist mein Lebenslauf im Anhang.",
    "Beigefügt finden Sie meinen Lebenslauf.",
    "Mein Lebenslauf hängt an.",
    "Anlage: Lebenslauf (PDF)",
    # other files, and other ways to say it
    "My thesis is attached.",
    "I have attached my grades and my transcript.",
    "My certificates are attached.",
    "Please find attached my research proposal.",
    "A short research proposal is attached.",
    "Resume attached",
    "Resume attached for your reference.",
    "I am sending you my CV with this email.",
    "With this email I am sending you my CV.",
    "Meine Masterarbeit habe ich angehängt.",
    "Meine Bachelorarbeit ist angehängt.",
    "Mein Exposé ist beigefügt.",
    "Meine Zeugnisse sind angehängt.",
    "Der Notenspiegel liegt bei.",
    "Mit dieser E-Mail sende ich Ihnen meinen Lebenslauf.",
    "Mit dieser Nachricht erhalten Sie meine Unterlagen.",
    "Mon mémoire est joint.",
    "Mon relevé de notes est joint.",
    "Je joins également mon relevé de notes.",
    "Bei Interesse finden Sie meinen Lebenslauf im Anhang.",
]
NOT_ATTACHED = [
    "I can attach my résumé if you like.",
    "I can send you my résumé as an attachment.",
    "I could also send my CV as an attachment to a later email.",
    "Would you like me to attach my résumé?",
    "Shall I attach my CV?",
    "Would it help if I attached my CV?",
    "I would be happy to attach my résumé.",
    "I have not attached my résumé.",
    "My CV is not attached.",
    "No file is attached.",
    "I did not attach a file, because many people do not like that.",
    "I like the attached modules of your product.",
    "The attached modules of your product are impressive.",
    "I am attached to open source.",
    "I attached a debugger to the running service.",
    "I built a service that attaches volumes to containers.",
    "I wrote the attachment upload of a mail client.",
    "I wrote a parser for email attachments.",
    "My résumé shows more projects.",
    "I am happy to send you my CV.",
    "I use Python with this message queue.",
    "I have no CV attached because many people do not like that.",
    "I like how your product handles attachments and attached documents.",
    "Je peux joindre mon CV si vous le souhaitez.",
    "Je peux vous envoyer mon CV en pièce jointe.",
    "Je pourrais vous envoyer mon CV en pièce jointe.",
    "Je n'ai pas joint mon CV.",
    "Mon CV n'est pas joint.",
    "Ce message est sans pièce jointe.",
    "J'ai rejoint une équipe de trois personnes.",
    "Je voudrais joindre votre équipe.",
    "J'ai joint le responsable par téléphone.",
    "J'ai développé la gestion des pièces jointes d'une messagerie.",
    "Je suis attaché à la qualité du code.",
    "Ich kann meinen Lebenslauf gern anhängen.",
    "Ich kann Ihnen meinen Lebenslauf als Anhang schicken.",
    "Gern könnte ich Ihnen meinen Lebenslauf im Anhang senden.",
    "Auf Wunsch schicke ich Ihnen meinen Lebenslauf als Anhang.",
    "Soll ich meinen Lebenslauf anhängen?",
    "Ich habe keinen Lebenslauf angehängt.",
    "Mein Lebenslauf ist nicht im Anhang.",
    "Mein Lebenslauf ist noch nicht beigefügt.",
    "Im Anhang Ihres Artikels steht eine Tabelle.",
    "Ich habe die Steuerung der Anlage programmiert.",
    "Ihre Anlagen laufen mit Rust.",
    "Ich habe Speicher an Container angehängt.",
    "Ich hänge an offener Software.",
    "Es hängt von Ihnen ab.",
    "Ich habe absichtlich nichts angehängt.",
    # an offer for later
    "Bei Interesse sende ich Ihnen gern meinen Lebenslauf als Anhang.",
    "Gern schicke ich Ihnen bei Interesse meine Zeugnisse als Anhang.",
    "Happy to send my CV as an attachment.",
    "I will gladly send my thesis as an attachment.",
    "Je vous enverrai volontiers mon CV en pièce jointe.",
    "Je serais heureux de vous envoyer mon mémoire en pièce jointe.",
    # something else than a file
    "I attach great value to clear documents.",
    "I attach importance to details.",
    "J'ai attaché une grande importance aux documents clairs.",
    "My thesis was about sensors attached to drones.",
    "Ich lege großen Wert auf meine Masterarbeit.",
    "Mon mémoire porte sur les bases de données.",
]


@pytest.mark.parametrize("text", ATTACHED)
def test_claim_of_an_attachment(text: str) -> None:
    message = f"Dear Sam Sample,\n\nThank you.\n\n{text}"
    assert text_warnings("Hello", message, has_file=False) == [attached(text)]
    assert text_warnings(text, "Hello.", has_file=False) == [attached(text)]
    # With a file it is true.
    assert text_warnings("Hello", message, has_file=True) == []


@pytest.mark.parametrize("text", NOT_ATTACHED)
def test_no_claim_of_an_attachment(text: str) -> None:
    assert text_warnings("Hello", text, has_file=False) == []


def test_template_claims_no_attachment(onboarded: TestClient, session: Session) -> None:
    for prospect in (make_startup(session), make_professor(session)):
        subject, body = direct_template(look_up(session, prospect))
        assert text_warnings(subject, body, has_file=False) == []


# --- warnings of a stored draft -------------------------------------------------------------


def edit(client: TestClient, draft_id: int, **changes: Any) -> dict[str, Any]:
    response = edit_draft(client, draft_id, **changes)
    assert response.status_code == 200, response.text
    return response.json()


def approve(client: TestClient, draft_id: int, **body: Any) -> tuple[int, str]:
    response = approve_draft(client, draft_id, **body)
    return response.status_code, response.json().get("detail") or response.json()["status"]


def test_negated_sentence_only_warns(onboarded: TestClient, session: Session) -> None:
    draft_id = write_to(onboarded, make_startup(session), CTO).json()["id"]
    sentence = "I know that this is not an advertised position."
    draft = edit(onboarded, draft_id, body=f"Hello,\n\n{sentence}")
    assert draft["warnings"] == [advertised(sentence)]
    assert approve(onboarded, draft_id) == (409, CONFIRM)
    assert approve(onboarded, draft_id, confirm_warnings=False) == (409, CONFIRM)
    session.expire_all()
    assert session.get(Draft, draft_id).status.value == "draft"
    assert approve_draft(onboarded, draft_id, sure=True).status_code == 422
    assert approve(onboarded, draft_id, confirm_warnings=True) == (200, "approved")
    assert onboarded.post(f"/api/drafts/{draft_id}/export").status_code == 200


def test_editing_recomputes_warnings(onboarded: TestClient, session: Session) -> None:
    draft_id = write_to(onboarded, make_startup(session), CTO).json()["id"]
    risky = "I read your blog."
    assert edit(onboarded, draft_id, body=risky)["warnings"] == [was_read(risky)]
    assert approve(onboarded, draft_id, confirm_warnings=True)[0] == 200
    # The confirmation was for the earlier text, whatever was changed since.
    draft = edit(onboarded, draft_id, subject="Your vacancy")
    assert draft["warnings"] == [advertised("Your vacancy"), was_read(risky)]
    assert approve(onboarded, draft_id) == (409, CONFIRM)
    assert edit(onboarded, draft_id, subject="Hello", body="Hello.")["warnings"] == []
    assert approve(onboarded, draft_id) == (200, "approved")


def test_imported_draft_has_warnings(onboarded: TestClient, session: Session) -> None:
    run = start_run(onboarded, make_startup(session), CTO)
    sentence = "Ihren Artikel habe ich mit Interesse gelesen."
    body = f"Guten Tag Sam Sample,\n\n{sentence}\n\nFreundliche Grüße"
    response = paste(onboarded, run, result(run["task_id"], body=body, language="de"))
    assert response.status_code == 200, response.text
    draft_id = response.json()["run"]["draft_id"]
    draft = onboarded.get(f"/api/drafts/{draft_id}").json()
    assert draft["warnings"] == [was_read(sentence)]
    assert approve(onboarded, draft_id) == (409, CONFIRM)


def test_job_drafts_have_no_warnings(onboarded: TestClient, session: Session) -> None:
    organization = make_startup(session).organization
    for kind in (ProspectKind.JOB, ProspectKind.RESEARCH):
        prospect = add_prospect(session, organization, kind, "Engineer", f"https://{kind}.example")
        draft_id = write_to(onboarded, prospect, JOBS).json()["id"]
        draft = edit(onboarded, draft_id, body="I read your job posting.")
        assert draft["warnings"] == []
        assert approve(onboarded, draft_id) == (200, "approved")


# --- people on the do-not-contact list ------------------------------------------------------


@pytest.mark.parametrize("address", [None, CTO])
def test_stored_text_that_names_a_listed_person(
    onboarded: TestClient, session: Session, address: str | None
) -> None:
    draft_id = write_to(onboarded, make_startup(session), JOBS).json()["id"]
    do_not_contact(onboarded, session, "Sam Sample", address)
    refusal = NAMES.format("Sam Sample")
    assert approve(onboarded, draft_id) == (409, refusal)
    for changes in (
        {"body": "Dear SAM  SÁMPLE,\n\nHello."},
        {"body": "Dear Sam\nSample,\n\nHello."},
        {"body": "Hello from Sam Sample's fan."},
        {"body": "Hello.", "subject": "For Sam Sample"},
    ):
        edit(onboarded, draft_id, **changes)
        assert approve(onboarded, draft_id) == (409, refusal)
    # Only whole words count, and Robin Sample, who is greeted, has the last name too.
    edit(onboarded, draft_id, subject="Hello", body="Hello Robin, I like samples. Balsam Sample.")
    assert approve(onboarded, draft_id) == (200, "approved")


@pytest.mark.parametrize("step", ["export", "export.eml"])
def test_person_listed_after_approval(onboarded: TestClient, session: Session, step: str) -> None:
    draft_id = write_to(onboarded, make_startup(session), JOBS).json()["id"]
    assert approve(onboarded, draft_id) == (200, "approved")
    do_not_contact(onboarded, session, "Sam Sample")
    refused = onboarded.post(f"/api/drafts/{draft_id}/{step}")
    assert refused.status_code == 409
    assert refused.json()["detail"] == NAMES.format("Sam Sample")
    session.expire_all()
    assert session.get(Draft, draft_id).status.value == "approved"


def test_person_without_a_channel_counts_too(onboarded: TestClient, session: Session) -> None:
    draft_id = write_to(onboarded, make_startup(session), JOBS).json()["id"]
    do_not_contact(onboarded, session, "Robin Sample")
    assert approve(onboarded, draft_id) == (200, "approved")
    edit(onboarded, draft_id, body="Hello Sam Sample, please ask Robin Sample.")
    assert approve(onboarded, draft_id) == (409, NAMES.format("Robin Sample"))


def test_name_is_found_without_its_title(onboarded: TestClient, session: Session) -> None:
    prospect = make_professor(session, name="Prof. Dr. Sam Sample")
    share_channel(session, prospect, ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL, OFFICE)
    add_person(session, prospect.organization, "Kim Example", "Group Leader", "https://x.example")
    session.commit()
    draft_id = write_to(onboarded, prospect, OFFICE).json()["id"]
    do_not_contact(onboarded, session, "Prof. Dr. Sam Sample")
    edit(onboarded, draft_id, body="Dear Sam Sample,\n\nHello.")
    assert approve(onboarded, draft_id) == (409, NAMES.format("Prof. Dr. Sam Sample"))
    edit(onboarded, draft_id, body="Dear Kim Example,\n\nHello.")
    assert approve(onboarded, draft_id) == (200, "approved")


def test_late_result_naming_a_listed_person(onboarded: TestClient, session: Session) -> None:
    run = start_run(onboarded, make_startup(session), JOBS)
    do_not_contact(onboarded, session, "Sam Sample")
    refused = paste(onboarded, run, result(run["task_id"]))
    assert (
        refused.status_code == 422 and NAMES_RESULT.format("Sam Sample") in refused.json()["detail"]
    )
    assert session.scalars(sa.select(Draft)).all() == []
    # The run is still waiting, so a corrected result can be pasted.
    body = result(run["task_id"])["body"].replace("Sam Sample", "Robin Sample")
    assert paste(onboarded, run, result(run["task_id"], body=body)).status_code == 200


def test_job_draft_must_not_name_a_listed_person(onboarded: TestClient, session: Session) -> None:
    organization = make_startup(session).organization
    job = add_prospect(session, organization, ProspectKind.JOB, "Engineer", "https://job.example")
    draft_id = write_to(onboarded, job, JOBS).json()["id"]
    edit(onboarded, draft_id, body="Dear Sam Sample,\n\nHello.")
    do_not_contact(onboarded, session, "Sam Sample")
    assert approve(onboarded, draft_id) == (409, NAMES.format("Sam Sample"))


# --- fields and labels ----------------------------------------------------------------------


def test_field_terms() -> None:
    assert list(FIELDS) == [
        "AI and machine learning",
        "Software engineering",
        "Data and databases",
        "Security, cloud and networks",
        "Health tech",
        "Quantum computing",
        "Fintech",
    ]
    for label, terms in FIELDS.items():
        assert len(terms) >= 6 and len({term.casefold() for term in terms}) == len(terms), label
        assert field_terms([label]) == list(terms)


ABOUT_FIELDS = {
    "AI and machine learning": (
        "We study neural networks and AI systems.",
        "Wir forschen zu maschinellem Lernen.",
        "Nous étudions l'apprentissage automatique.",
    ),
    "Software engineering": (
        "We work on software testing.",
        "Unser Thema ist die Softwarearchitektur.",
        "Notre équipe travaille en génie logiciel.",
    ),
    "Data and databases": (
        "We build databases.",
        "Wir bauen Datenbanksysteme.",
        "Nous construisons des bases de données.",
    ),
    "Security, cloud and networks": (
        "We work on network security.",
        "Wir forschen zu verteilten Systemen.",
        "Nous étudions la sécurité informatique.",
    ),
    "Health tech": (
        "We work on medical imaging.",
        "Unser Thema ist die Medizintechnik.",
        "Nous travaillons sur l'imagerie médicale.",
    ),
    "Quantum computing": (
        "We design quantum algorithms.",
        "Wir programmieren Quantencomputer.",
        "Nous programmons des ordinateurs quantiques.",
    ),
    "Fintech": (
        "We work on fraud detection.",
        "Wir verbessern den Zahlungsverkehr.",
        "Nous améliorons les moyens de paiement.",
    ),
}
ABOUT_NO_FIELD = (
    "J'ai commencé mes études à Lisbonne et j'ai enseigné pendant deux ans.",
    "Our software is in the cloud, and we protect your personal data.",
    "Le logiciel est gratuit. Vos données personnelles sont protégées.",
    "Unsere Software ist sicher. Ihre Daten sind geschützt.",
)


def fields_of(text: str) -> set[str]:
    return {label for label, terms in FIELDS.items() if Terms(terms).found_in(text)}


@pytest.mark.parametrize("label", list(FIELDS))
def test_each_field_has_terms_in_three_languages(label: str) -> None:
    for text in ABOUT_FIELDS[label]:
        assert fields_of(text) == {label}, text


@pytest.mark.parametrize("text", ABOUT_NO_FIELD)
def test_common_words_belong_to_no_field(text: str) -> None:
    assert fields_of(text) == set()


def test_own_fields_give_themselves() -> None:
    assert field_terms([]) == [] and field_terms(["  "]) == []
    assert field_terms([" Robotics ", "robotics", "Compiler  design"]) == [
        "Robotics",
        "Compiler design",
    ]
    assert field_terms(["quantum computing"]) == list(FIELDS["Quantum computing"])
    both = field_terms(["Fintech", "Robotics", "Quantum computing"])
    assert both == [*FIELDS["Fintech"], "Robotics", *FIELDS["Quantum computing"]]


def test_position_labels() -> None:
    assert POSITION_LABELS == {
        WantedPosition.JUNIOR_JOB: "Junior full-time job",
        WantedPosition.ANY_SOFTWARE: "Any software role that fits",
        WantedPosition.INTERNSHIP: "Internship or graduate job",
        WantedPosition.DOCTORATE: "Doctorate",
        WantedPosition.RESEARCH_JOB: "Research job",
        WantedPosition.RESEARCH_STAY: "Research stay or internship",
    }
