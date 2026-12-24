"""Transparent scoring: every point is explained and adds up to the total."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.enums import ProspectKind, RemotePolicy, SourceType
from prospectai.db.models import Prospect
from prospectai.schemas.direct import read_signal
from prospectai.services.research_fields import field_terms
from prospectai.services.scoring import (
    DEFAULT_WEIGHTS,
    Goals,
    Scorer,
    SourceRecord,
    Subject,
    Terms,
    WeightsError,
    rescore,
    subject_for,
    validate_weights,
)
from tests.direct_data import make_professor, make_startup
from tests.research_data import make_item, make_result, new_run

NOW = datetime(2026, 6, 15, 12, tzinfo=UTC)
GOALS = Goals(
    skills=["Python", "FastAPI", "PostgreSQL", "Docker", "Kubernetes", "Rust"],
    target_roles=["Backend Engineer"],
    target_industries=["Health tech"],
    services_offered=["API development"],
    target_countries=["DE", "NL"],
    work_authorization={"DE": "citizen", "FR": "not_authorized", "NL": "requires_sponsorship"},
)
OFFICIAL = SourceRecord(
    SourceType.OFFICIAL_WEBSITE, "https://jobs.example.com/acme/1", NOW - timedelta(days=1), True
)


def job(**overrides: object) -> Subject:
    values: dict[str, object] = {
        "kind": ProspectKind.JOB,
        "title": "Senior Backend Engineer (Python)",
        "text": "Health tech payments API with Python, FastAPI and PostgreSQL.",
        "country": "DE",
        "remote_policy": RemotePolicy.HYBRID,
        "posted_at": NOW - timedelta(days=3),
        "sources": [OFFICIAL],
    }
    values.update(overrides)
    return Subject(**values)  # type: ignore[arg-type]


def criterion(result, key: str):
    return next(c for c in result.criteria if c.key == key)


def test_default_weights_follow_the_specification() -> None:
    assert DEFAULT_WEIGHTS == {
        "fit": 35,
        "relevance": 25,
        "evidence": 15,
        "location": 15,
        "freshness": 10,
    }
    assert validate_weights(DEFAULT_WEIGHTS) == DEFAULT_WEIGHTS


@pytest.mark.parametrize(
    "weights",
    [
        {"fit": 100},
        {**DEFAULT_WEIGHTS, "fit": 36},
        {**DEFAULT_WEIGHTS, "fit": -5, "relevance": 65},
        {**DEFAULT_WEIGHTS, "fit": True},
        {**DEFAULT_WEIGHTS, "extra": 0},
    ],
)
def test_invalid_weights_are_rejected(weights: dict) -> None:
    with pytest.raises(WeightsError):
        validate_weights(weights)


def test_every_point_is_explained_and_adds_up() -> None:
    result = Scorer(GOALS, now=NOW).score(job())

    fit = criterion(result, "fit")
    assert fit.points == 21  # 3 of 5 skills needed for the full score: 35 * 0.6
    assert "Python, FastAPI, PostgreSQL" in fit.reasons[0]
    relevance = criterion(result, "relevance")
    assert relevance.points == 25
    assert any("title matches: Backend Engineer" in r for r in relevance.reasons)
    evidence = criterion(result, "evidence")
    assert evidence.points == 11  # excerpt 0.4 + official 0.3 = 0.7 of 15 = 10.5, rounded up
    location = criterion(result, "location")
    assert location.points == 15
    assert any("citizen" in r for r in location.reasons)
    assert criterion(result, "freshness").points == 10

    assert result.total == sum(c.points for c in result.criteria) == 82
    assert all(c.reasons for c in result.criteria)


def test_missing_facts_earn_no_points_and_say_why() -> None:
    subject = Subject(kind=ProspectKind.JOB, title="Engineer", text="")
    result = Scorer(Goals(), now=NOW).score(subject)
    assert result.total == 8  # only "no target countries set" earns half of location
    assert "no skills" in criterion(result, "fit").reasons[0]
    assert "measure relevance" in criterion(result, "relevance").reasons[0]
    assert criterion(result, "evidence").reasons == ["No source is stored for this prospect."]
    assert criterion(result, "freshness").reasons == ["No date is known."]


def test_freshness_uses_deadline_and_dates() -> None:
    scorer = Scorer(GOALS, now=NOW)
    passed = scorer.score(job(deadline_at=NOW - timedelta(days=1)))
    assert criterion(passed, "freshness").points == 0
    assert "deadline passed" in criterion(passed, "freshness").reasons[0]

    soon = scorer.score(job(deadline_at=NOW + timedelta(days=2, hours=1)))
    assert any("deadline is in 2 days" in r for r in criterion(soon, "freshness").reasons)

    old = scorer.score(job(posted_at=NOW - timedelta(days=200)))
    assert criterion(old, "freshness").points == 1

    undated = scorer.score(job(posted_at=None))
    assert criterion(undated, "freshness").points == 7  # capped at 70% without a posting date
    assert "No posting date" in criterion(undated, "freshness").reasons[0]


def test_work_authorization_comes_from_the_profile_only() -> None:
    scorer = Scorer(GOALS, now=NOW)
    sponsorship = scorer.score(job(country="NL"))
    assert criterion(sponsorship, "location").points == 8  # halved: 7.5 rounds up
    outside = scorer.score(job(country="FR"))
    assert criterion(outside, "location").points == 0
    remote_outside = scorer.score(job(country="FR", remote_policy=RemotePolicy.REMOTE))
    assert criterion(remote_outside, "location").points == 6  # 0.8, halved
    unknown = scorer.score(job(country="AT"))
    assert any("not set in your profile" in r for r in criterion(unknown, "location").reasons)
    # Client work is not employment: authorization is not applied.
    client = scorer.score(job(kind=ProspectKind.CLIENT, country="NL"))
    assert criterion(client, "location").points == 15


def test_evidence_quality_rewards_independent_official_sources() -> None:
    second = SourceRecord(SourceType.WEB_SEARCH, "https://news.example.org/a", NOW, False)
    result = Scorer(GOALS, now=NOW).score(
        job(sources=[OFFICIAL, second], in_official_register=True)
    )
    assert criterion(result, "evidence").points == 15
    weak = Scorer(GOALS, now=NOW).score(job(sources=[second]))
    assert criterion(weak, "evidence").points == 0
    assert "web search only" in " ".join(criterion(weak, "evidence").reasons)


def test_client_fit_counts_services() -> None:
    subject = job(kind=ProspectKind.CLIENT, title="Acme needs API development", text="")
    result = Scorer(GOALS, now=NOW).score(subject)
    assert "API development" in criterion(result, "fit").reasons[0]
    assert "title matches: API development" in " ".join(criterion(result, "relevance").reasons)


def test_campaign_weights_change_the_total() -> None:
    only_fit = {"fit": 100, "relevance": 0, "evidence": 0, "location": 0, "freshness": 0}
    result = Scorer(GOALS, only_fit, now=NOW).score(job())
    assert result.total == 60
    assert result.weights == only_fit


def test_terms_are_literal_whole_words() -> None:
    terms = Terms(["C++", "Go", "a.b", "(a+)+$", "Node.js"])
    assert terms.found_in("We use C++ and Golang with node.js") == ["C++", "Node.js"]
    assert terms.found_in("axb") == []
    started = time.perf_counter()
    assert terms.found_in("a" * 50_000 + "!") == []
    assert time.perf_counter() - started < 1


def test_imported_prospects_are_scored_and_rescored(
    onboarded: TestClient, session: Session
) -> None:
    run = new_run(onboarded)
    content = make_result(run["task_id"], [make_item()])
    response = onboarded.post(
        f"/api/research/runs/{run['id']}/import", json={"content": json.dumps(content)}
    )
    assert response.status_code == 200, response.text
    prospect = session.scalars(sa.select(Prospect)).one()
    breakdown = prospect.score_breakdown
    assert prospect.score_total == breakdown["total"]
    assert [c["key"] for c in breakdown["criteria"]] == list(DEFAULT_WEIGHTS)
    assert sum(c["points"] for c in breakdown["criteria"]) == prospect.score_total
    fit_before = breakdown["criteria"][0]["points"]
    assert fit_before > 0

    # Changing the skills in the profile scores every prospect again.
    assert onboarded.put("/api/profile", json={"skills": ["Haskell"]}).status_code == 200
    session.expire_all()
    prospect = session.scalars(sa.select(Prospect)).one()
    assert prospect.score_breakdown["criteria"][0]["points"] == 0


# Points of all criteria and the reasons for relevance and freshness, as they were before
# startups and professors had their own rules.
UNDATED = {
    "title": "Platform team",
    "text": "A Backend Engineer for API development with Python.",
    "posted_at": None,
}
WEIGHTING = "Roles count 60%, industries 40%."
INDUSTRY, NO_INDUSTRY = (
    "Matches your target industries: Health tech.",
    "None of your target industries is mentioned.",
)
READ_ONLY = [
    "No posting date is published; the source was read 1 day ago.",
    "Without a posting date, at most 70% of this score is given.",
]
UNCHANGED = [
    ("job", {}, [21, 25, 11, 8, 10], "The title matches: Backend Engineer."),
    (
        "job",
        UNDATED,
        [7, 8, 11, 8, 7],
        "Mentioned in the description, not the title: Backend Engineer.",
    ),
    (
        "client",
        {},
        [21, 10, 11, 15, 10],
        "None of your services or campaign keywords is mentioned.",
    ),
    (
        "client",
        UNDATED,
        [14, 8, 11, 15, 7],
        "Mentioned in the description, not the title: API development.",
    ),
    ("research", {}, [21, 25, 11, 8, 10], "The title matches: Backend Engineer."),
    (
        "research",
        UNDATED,
        [7, 8, 11, 8, 7],
        "Mentioned in the description, not the title: Backend Engineer.",
    ),
]


@pytest.mark.parametrize(("kind", "changes", "points", "reason"), UNCHANGED)
def test_job_client_research_scores_are_unchanged(
    kind: str, changes: dict, points: list[int], reason: str
) -> None:
    subject = job(kind=ProspectKind(kind), country="NL", **changes)
    result = Scorer(GOALS, now=NOW).score(subject)
    assert [c.points for c in result.criteria] == points
    industry = NO_INDUSTRY if changes else INDUSTRY
    assert criterion(result, "relevance").reasons == [reason, industry, WEIGHTING]
    dated = ["Posted 3 days ago."]
    assert criterion(result, "freshness").reasons == (READ_ONLY if changes else dated)


def startup(**overrides: object) -> Subject:
    values: dict[str, object] = {
        "kind": ProspectKind.STARTUP,
        "title": "Acme Example raises a seed round",
        "text": "Every Backend Engineer here works on our health tech API.",
        "posted_at": NOW - timedelta(days=10),
    }
    return job(**{**values, **overrides})


def test_startup_relevance_and_freshness() -> None:
    scorer = Scorer(GOALS, now=NOW)
    result = scorer.score(startup())
    # The title is a headline, so a role in the description is worth as much.
    relevance = criterion(result, "relevance")
    assert relevance.points == 25
    assert relevance.reasons == [
        "The growth sign or the description mentions: Backend Engineer.",
        "Matches your target industries: Health tech.",
        WEIGHTING,
    ]
    in_title = scorer.score(startup(title="A new Backend Engineer joins", text="Health tech."))
    assert criterion(in_title, "relevance").points == 25
    neither = criterion(scorer.score(startup(text="We bake bread.")), "relevance")
    assert neither.points == 0
    assert neither.reasons[0] == "None of your target roles or campaign keywords is mentioned."
    keyword = Scorer(Goals(keywords=["bread"]), now=NOW).score(startup(text="We bake bread."))
    assert criterion(keyword, "relevance").points == 25

    assert criterion(result, "freshness").points == 7
    assert criterion(result, "freshness").reasons == ["The growth sign is 10 days old."]
    for days, points in ((7, 10), (30, 7), (90, 4), (91, 1)):
        aged = scorer.score(startup(posted_at=NOW - timedelta(days=days)))
        assert criterion(aged, "freshness").points == points


def test_undated_growth_sign_counts_from_the_day_it_was_read() -> None:
    scorer = Scorer(GOALS, now=NOW)
    # The sources were read yesterday, but the page of the sign 20 days ago.
    read = startup(posted_at=None, signal_date=(NOW - timedelta(days=20)).date())
    freshness = criterion(scorer.score(read), "freshness")
    assert freshness.points == 7
    assert freshness.reasons == [
        "The page about the growing team shows no date. It was read 20 days ago."
    ]
    today = criterion(scorer.score(startup(posted_at=None, signal_date=NOW.date())), "freshness")
    assert today.points == 7
    assert today.reasons == [
        "The page about the growing team shows no date. It was read 0 days ago.",
        "Without a published date, at most 70% of this score is given.",
    ]
    unknown = criterion(scorer.score(startup(posted_at=None)), "freshness")
    assert (unknown.points, unknown.reasons) == (0, ["No date is known."])


def professor(**overrides: object) -> Subject:
    values: dict[str, object] = {
        "kind": ProspectKind.PROFESSOR,
        "title": "Query planning for shared databases",
        "text": "The group works on query optimization.",
        "posted_at": None,
        "goal_terms": tuple(field_terms(["Data and databases"])),
        "signal_year": NOW.year,
    }
    return job(**{**values, **overrides})


def test_professor_relevance_and_freshness() -> None:
    scorer = Scorer(GOALS, now=NOW)
    # Neither target roles nor industries count here: only the chosen fields and the keywords.
    relevance = criterion(scorer.score(professor()), "relevance")
    assert relevance.points == 25
    assert relevance.reasons == [
        "The research topic or the description mentions: databases, query optimization."
    ]
    other = professor(title="Soil", text="A Backend Engineer in health tech.")
    missing = criterion(scorer.score(other), "relevance")
    assert missing.points == 0
    assert missing.reasons == ["None of your research fields or campaign keywords is mentioned."]
    keyword = Scorer(Goals(keywords=["soil"]), now=NOW).score(other)
    assert criterion(keyword, "relevance").points == 25
    nothing = criterion(Scorer(Goals(), now=NOW).score(professor(goal_terms=())), "relevance")
    assert nothing.points == 0
    assert nothing.reasons == ["Add research fields or campaign keywords to measure relevance."]

    for year, points in ((NOW.year, 10), (NOW.year - 1, 10), (NOW.year - 2, 5)):
        freshness = criterion(scorer.score(professor(signal_year=year)), "freshness")
        assert freshness.points == points
        assert freshness.reasons[0] == f"The research work is from {year}."
    assert freshness.reasons[1:] == ["Work from before last year earns half of this score."]
    undated = criterion(scorer.score(professor(signal_year=None)), "freshness")
    assert (undated.points, undated.reasons) == (0, ["No date is known."])


def test_stored_startups_and_professors_are_scored_by_their_own_rules(
    onboarded: TestClient, session: Session
) -> None:
    group = make_professor(session)
    company = make_startup(session, posted_at=None)
    rescore(session)
    subjects = {p.id: subject_for(p, p.opportunity, p.organization, []) for p in (group, company)}
    assert "databases" in subjects[group.id].goal_terms
    assert subjects[group.id].signal_year == company.created_at.year
    assert subjects[company.id].goal_terms == ()
    assert subjects[company.id].signal_date == read_signal(company.opportunity).date
    reasons = {
        p.id: {c["key"]: c["reasons"][0] for c in p.score_breakdown["criteria"]}
        for p in (group, company)
    }
    assert "research topic" in reasons[group.id]["relevance"]
    assert reasons[group.id]["freshness"].startswith("The research work is from ")
    # A sign that can no longer be read counts as no sign.
    group.opportunity.signal = {"type": "publication"}
    assert subject_for(group, group.opportunity, None, []).signal_year is None
