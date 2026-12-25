"""Transparent prospect scoring out of 100.

Five criteria share 100 points. Each criterion gives a fraction from 0 to 1 together with
the reasons for it, and its points are that fraction of its weight, rounded. The total is
the sum of the points, so the user can check every point against the stored data.

Scoring is plain rules over data that is already stored: no model is involved and nothing
is guessed. A missing fact earns no points and says so. Contact eligibility is a separate,
mandatory check (Phase 5); a high score never overrides it.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, time
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.countries import COUNTRIES
from prospectai.db.base import utcnow
from prospectai.db.enums import (
    DIRECT_KINDS,
    ProspectKind,
    RemotePolicy,
    SourceType,
    WorkAuthorization,
)
from prospectai.db.models import Campaign, Evidence, Opportunity, Organization, Prospect
from prospectai.schemas.direct import read_request, read_signal
from prospectai.services.direct import with_university
from prospectai.services.normalize import domain_of
from prospectai.services.research_fields import field_terms

SCORING_VERSION = 1
CRITERIA: dict[str, str] = {
    "fit": "Professional and technical fit",
    "relevance": "Opportunity relevance",
    "evidence": "Quality of source evidence",
    "location": "Location and eligibility fit",
    "freshness": "Freshness",
}
DEFAULT_WEIGHTS: dict[str, int] = {
    "fit": 35,
    "relevance": 25,
    "evidence": 15,
    "location": 15,
    "freshness": 10,
}
# Matching this many of the user's skills earns the full fit score.
FULL_FIT_MATCHES = 5
# Without a published date, the day the page was read earns at most this share of freshness.
UNDATED_CAP = 0.7
MAX_LISTED = 8
SOURCE_LABELS = {
    SourceType.OFFICIAL_WEBSITE: "the organization's own website",
    SourceType.JOB_BOARD_API: "a job board's official API",
    SourceType.COMPANY_REGISTRY: "an official company register",
    SourceType.RESEARCH_DATABASE: "a research database",
    SourceType.PUBLIC_DATASET: "a public dataset",
}
CLEARED = {
    WorkAuthorization.CITIZEN: "citizen",
    WorkAuthorization.PERMANENT_RESIDENT: "permanent resident",
    WorkAuthorization.WORK_PERMIT: "work permit",
}


class WeightsError(ValueError):
    """Scoring weights that are incomplete or do not add up to 100."""


def validate_weights(weights: Mapping[str, Any]) -> dict[str, int]:
    if set(weights) != set(CRITERIA):
        raise WeightsError(f"Give a weight for each of: {', '.join(CRITERIA)}.")
    result: dict[str, int] = {}
    for key in CRITERIA:
        value = weights[key]
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
            raise WeightsError(f"The weight for {CRITERIA[key].lower()} must be 0 to 100.")
        result[key] = value
    if sum(result.values()) != 100:
        raise WeightsError(f"Weights must add up to 100, not {sum(result.values())}.")
    return result


def campaign_weights(campaign: Campaign | None) -> dict[str, int]:
    if campaign is None or not campaign.scoring_weights:
        return dict(DEFAULT_WEIGHTS)
    try:
        return validate_weights(campaign.scoring_weights)
    except WeightsError:
        return dict(DEFAULT_WEIGHTS)


# --- inputs and results ----------------------------------------------------------------------


@dataclass(frozen=True)
class Goals:
    """What the user is looking for: their profile plus the campaign's own settings."""

    skills: Sequence[str] = ()
    target_roles: Sequence[str] = ()
    target_industries: Sequence[str] = ()
    services_offered: Sequence[str] = ()
    keywords: Sequence[str] = ()
    target_countries: Sequence[str] = ()
    work_authorization: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class SourceRecord:
    source_type: SourceType
    source_url: str
    retrieved_at: datetime
    has_excerpt: bool


@dataclass(frozen=True)
class Subject:
    """The stored facts about one prospect that scoring may use."""

    kind: ProspectKind
    title: str
    text: str
    country: str | None = None
    remote_policy: RemotePolicy = RemotePolicy.UNKNOWN
    posted_at: datetime | None = None
    deadline_at: datetime | None = None
    sources: Sequence[SourceRecord] = ()
    in_official_register: bool = False
    # The rest is only for startups and professors, where no job is advertised.
    # What the chosen research fields of a professor are looked for by.
    goal_terms: tuple[str, ...] = ()
    # When the research work of a professor was published.
    signal_year: int | None = None
    # The day of a startup's growth sign. Without `posted_at` it is the day its page was read.
    signal_date: date | None = None


@dataclass
class CriterionScore:
    key: str
    label: str
    weight: int
    fraction: float
    points: int
    reasons: list[str]


@dataclass
class ScoreResult:
    total: int
    weights: dict[str, int]
    criteria: list[CriterionScore]

    def breakdown(self, scored_at: datetime) -> dict[str, Any]:
        return {
            "version": SCORING_VERSION,
            "total": self.total,
            "weights": self.weights,
            "criteria": [asdict(c) for c in self.criteria],
            "scored_at": scored_at.isoformat(),
        }


# --- matching --------------------------------------------------------------------------------


class Terms:
    """Case-insensitive whole-word matching for a fixed list of terms.

    Terms are escaped, so user input is never treated as a pattern, and each search is a
    plain literal scan with simple boundary checks.
    """

    def __init__(self, terms: Iterable[str]) -> None:
        self.items: list[tuple[str, re.Pattern[str]]] = []
        seen: set[str] = set()
        for term in terms:
            folded = " ".join(term.split()).casefold()
            if folded and folded not in seen:
                seen.add(folded)
                pattern = re.compile(rf"(?<!\w){re.escape(folded)}(?!\w)")
                self.items.append((term.strip(), pattern))

    def __bool__(self) -> bool:
        return bool(self.items)

    def __len__(self) -> int:
        return len(self.items)

    def found_in(self, text: str) -> list[str]:
        folded = " ".join(text.split()).casefold()
        return [term for term, pattern in self.items if pattern.search(folded)]

    def spans(self, text: str) -> list[tuple[int, int, str]]:
        """Start and end of every match in `text.casefold()`, with its term."""
        folded = text.casefold()
        return [
            (match.start(), match.end(), term)
            for term, pattern in self.items
            for match in pattern.finditer(folded)
        ]


def _listing(values: Sequence[str]) -> str:
    shown = ", ".join(values[:MAX_LISTED])
    extra = len(values) - MAX_LISTED
    return f"{shown} and {extra} more" if extra > 0 else shown


def _country_name(code: str) -> str:
    return COUNTRIES.get(code, code)


def _days_ago(moment: datetime, now: datetime) -> int:
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return max(0, (now - moment).days)


def _age_fraction(days: int) -> float:
    if days <= 7:
        return 1.0
    if days <= 30:
        return 0.7
    return 0.4 if days <= 90 else 0.1


def _points(weight: int, fraction: float) -> int:
    """Half rounds up (10.5 -> 11), as people expect; float noise is removed first."""
    return math.floor(round(weight * fraction, 6) + 0.5)


def _plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"


# --- scorer ----------------------------------------------------------------------------------


class Scorer:
    """Scores prospects for one set of goals and weights."""

    def __init__(
        self, goals: Goals, weights: Mapping[str, int] | None = None, now: datetime | None = None
    ) -> None:
        self.goals = goals
        self.weights = validate_weights(weights) if weights is not None else dict(DEFAULT_WEIGHTS)
        self.now = now or utcnow()
        self.skills = Terms(goals.skills)
        self.skills_and_services = Terms([*goals.services_offered, *goals.skills])
        self.roles_and_keywords = Terms([*goals.keywords, *goals.target_roles])
        self.services_and_keywords = Terms([*goals.keywords, *goals.services_offered])
        self.industries = Terms(goals.target_industries)
        self.countries = {c.upper() for c in goals.target_countries}

    def score(self, subject: Subject) -> ScoreResult:
        parts = {
            "fit": self._fit(subject),
            "relevance": self._relevance(subject),
            "evidence": self._evidence(subject),
            "location": self._location(subject),
            "freshness": self._freshness(subject),
        }
        criteria = []
        for key, (fraction, reasons) in parts.items():
            fraction = min(1.0, max(0.0, fraction))
            weight = self.weights[key]
            criteria.append(
                CriterionScore(
                    key=key,
                    label=CRITERIA[key],
                    weight=weight,
                    fraction=round(fraction, 3),
                    points=_points(weight, fraction),
                    reasons=reasons,
                )
            )
        total = min(100, sum(c.points for c in criteria))
        return ScoreResult(total=total, weights=dict(self.weights), criteria=criteria)

    # Each criterion returns (fraction, reasons).

    def _fit(self, subject: Subject) -> tuple[float, list[str]]:
        terms = self.skills_and_services if subject.kind == ProspectKind.CLIENT else self.skills
        what = "skills or services" if subject.kind == ProspectKind.CLIENT else "skills"
        if not terms:
            return 0.0, [f"Your profile lists no {what}, so fit cannot be measured."]
        found = terms.found_in(f"{subject.title}\n{subject.text}")
        if not found:
            return 0.0, [f"None of your {what} is mentioned."]
        target = min(FULL_FIT_MATCHES, len(terms))
        return len(found) / target, [
            f"Mentions {len(found)} of your {what}: {_listing(found)}.",
            f"{target} or more matches earn the full score.",
        ]

    def _relevance(self, subject: Subject) -> tuple[float, list[str]]:
        if subject.kind == ProspectKind.PROFESSOR:
            return self._research_relevance(subject)
        if subject.kind == ProspectKind.CLIENT:
            goal_terms, goal_label = self.services_and_keywords, "services or campaign keywords"
        else:
            goal_terms, goal_label = self.roles_and_keywords, "target roles or campaign keywords"
        if not goal_terms and not self.industries:
            return 0.0, [f"Add {goal_label} or target industries to measure relevance."]

        reasons: list[str] = []
        goal = 0.0
        if goal_terms:
            in_title = goal_terms.found_in(subject.title)
            in_text = goal_terms.found_in(subject.text)
            if subject.kind == ProspectKind.STARTUP and (in_title or in_text):
                # The title is a headline about the growth, so a role is rarely in it.
                goal = 1.0
                found = list(dict.fromkeys([*in_title, *in_text]))
                reasons.append(f"The growth sign or the description mentions: {_listing(found)}.")
            elif in_title:
                goal = 1.0
                reasons.append(f"The title matches: {_listing(in_title)}.")
            elif in_text:
                goal = 0.5
                reasons.append(f"Mentioned in the description, not the title: {_listing(in_text)}.")
            else:
                reasons.append(f"None of your {goal_label} is mentioned.")
        industry = 0.0
        if self.industries:
            found = self.industries.found_in(f"{subject.title}\n{subject.text}")
            if found:
                industry = 1.0
                reasons.append(f"Matches your target industries: {_listing(found)}.")
            else:
                reasons.append("None of your target industries is mentioned.")

        if goal_terms and self.industries:
            return 0.6 * goal + 0.4 * industry, [*reasons, "Roles count 60%, industries 40%."]
        return (goal if goal_terms else industry), reasons

    def _research_relevance(self, subject: Subject) -> tuple[float, list[str]]:
        """Only what the user wants to research. Target roles and industries are about companies."""
        terms = Terms([*self.goals.keywords, *subject.goal_terms])
        if not terms:
            return 0.0, ["Add research fields or campaign keywords to measure relevance."]
        in_title, in_text = terms.found_in(subject.title), terms.found_in(subject.text)
        found = list(dict.fromkeys([*in_title, *in_text]))
        if not found:
            return 0.0, ["None of your research fields or campaign keywords is mentioned."]
        return 1.0, [f"The research topic or the description mentions: {_listing(found)}."]

    def _evidence(self, subject: Subject) -> tuple[float, list[str]]:
        sources = list(subject.sources)
        if not sources:
            return 0.0, ["No source is stored for this prospect."]
        fraction = 0.0
        reasons: list[str] = []
        if any(s.has_excerpt for s in sources):
            fraction += 0.4
            reasons.append("An excerpt was copied from the source page.")
        else:
            reasons.append("No excerpt was copied from the source page.")
        strong = [s.source_type for s in sources if s.source_type in SOURCE_LABELS]
        if strong:
            fraction += 0.3
            reasons.append(f"Comes from {SOURCE_LABELS[strong[0]]}.")
        else:
            reasons.append("Found through web search only.")
        domains = {domain_of(s.source_url) for s in sources} - {None}
        if len(domains) >= 2:
            fraction += 0.15
            reasons.append(f"Confirmed by {len(domains)} independent websites.")
        else:
            reasons.append("Only one website confirms it.")
        if subject.in_official_register:
            fraction += 0.15
            reasons.append("The organization is listed in an official register.")
        return fraction, reasons

    def _location(self, subject: Subject) -> tuple[float, list[str]]:
        country = (subject.country or "").upper() or None
        remote = subject.remote_policy == RemotePolicy.REMOTE
        reasons: list[str] = []
        if not self.countries:
            fraction = 0.5
            reasons.append("You have not set target countries.")
        elif country and country in self.countries:
            fraction = 1.0
            reasons.append(f"In {_country_name(country)}, one of your target countries.")
        elif remote:
            fraction = 0.8
            reasons.append("Remote. Check which countries the remote work is open to.")
        elif country:
            fraction = 0.0
            reasons.append(f"In {_country_name(country)}, which is not a target country.")
        else:
            fraction = 0.4
            reasons.append("The source does not say where the work is.")

        if subject.kind == ProspectKind.CLIENT or not country:
            return fraction, reasons
        status = self.goals.work_authorization.get(country, WorkAuthorization.UNKNOWN)
        name = _country_name(country)
        if status in CLEARED:
            reasons.append(f"You can work in {name} ({CLEARED[WorkAuthorization(status)]}).")
        elif status == WorkAuthorization.REQUIRES_SPONSORSHIP:
            fraction *= 0.5
            reasons.append(f"You need visa sponsorship in {name}, which halves this score.")
        elif status == WorkAuthorization.NOT_AUTHORIZED:
            fraction = fraction * 0.5 if remote else 0.0
            reasons.append(
                f"You said you cannot work in {name}."
                + (" It may still be possible as remote work." if remote else "")
            )
        else:
            reasons.append(f"Your work authorization for {name} is not set in your profile.")
        return fraction, reasons

    def _freshness(self, subject: Subject) -> tuple[float, list[str]]:
        if subject.kind in DIRECT_KINDS:
            return self._signal_freshness(subject)
        reasons: list[str] = []
        if subject.deadline_at is not None:
            deadline = subject.deadline_at
            if deadline.tzinfo is None:
                deadline = deadline.replace(tzinfo=UTC)
            if deadline < self.now:
                return 0.0, [f"The deadline passed on {deadline.date().isoformat()}."]
            days_left = (deadline - self.now).days
            if days_left <= 7:
                reasons.append(f"The deadline is in {_plural(days_left, 'day')}.")

        if subject.posted_at is not None:
            age = _days_ago(subject.posted_at, self.now)
            reasons.insert(0, f"Posted {_plural(age, 'day')} ago.")
            cap = 1.0
        elif subject.sources:
            latest = max(s.retrieved_at for s in subject.sources)
            age = _days_ago(latest, self.now)
            reasons.insert(
                0, f"No posting date is published; the source was read {_plural(age, 'day')} ago."
            )
            cap = UNDATED_CAP
        else:
            return 0.0, ["No date is known."]

        fraction = _age_fraction(age)
        if cap < fraction:
            reasons.append("Without a posting date, at most 70% of this score is given.")
        return min(fraction, cap), reasons

    def _signal_freshness(self, subject: Subject) -> tuple[float, list[str]]:
        """By the growth sign of a startup or the work of a professor: there is no posting."""
        if subject.kind == ProspectKind.PROFESSOR:
            if subject.signal_year is None:
                return 0.0, ["No date is known."]
            reasons = [f"The research work is from {subject.signal_year}."]
            if subject.signal_year >= self.now.year - 1:
                return 1.0, reasons
            return 0.5, [*reasons, "Work from before last year earns half of this score."]
        if subject.posted_at is not None:
            age = _days_ago(subject.posted_at, self.now)
            return _age_fraction(age), [f"The growth sign is {_plural(age, 'day')} old."]
        if subject.signal_date is None:
            return 0.0, ["No date is known."]
        age = _days_ago(datetime.combine(subject.signal_date, time(), UTC), self.now)
        reasons = [
            f"The page about the growing team shows no date. It was read {_plural(age, 'day')} ago."
        ]
        fraction = _age_fraction(age)
        if fraction > UNDATED_CAP:
            reasons.append("Without a published date, at most 70% of this score is given.")
        return min(fraction, UNDATED_CAP), reasons


# --- database --------------------------------------------------------------------------------


def goals_for(campaign: Campaign) -> Goals:
    profile = campaign.profile
    return Goals(
        skills=list(profile.skills or []),
        target_roles=list(profile.target_roles or []),
        target_industries=list(profile.target_industries or []),
        services_offered=list(profile.services_offered or []),
        keywords=list(campaign.keywords or []),
        target_countries=list(campaign.target_countries or profile.target_countries or []),
        work_authorization=dict(profile.work_authorization or {}),
    )


def subject_for(
    prospect: Prospect,
    opportunity: Opportunity | None,
    organization: Organization | None,
    evidence: Sequence[Evidence],
) -> Subject:
    texts = []
    if opportunity is not None:
        texts += [opportunity.description or "", opportunity.requirements_text or ""]
    if organization is not None:
        texts.append(organization.description or "")
    title = opportunity.title if opportunity else (organization.name if organization else "")
    # The register knows the university, not its research groups.
    places = with_university(organization)
    signal = request = None
    if prospect.kind in DIRECT_KINDS:
        signal = read_signal(opportunity) if opportunity else None
        request = read_request(prospect)
    return Subject(
        kind=prospect.kind,
        title=title,
        text="\n".join(t for t in texts if t),
        country=(opportunity.country if opportunity else None)
        or next((place.country for place in places if place.country), None),
        remote_policy=opportunity.remote_policy if opportunity else RemotePolicy.UNKNOWN,
        posted_at=opportunity.posted_at if opportunity else None,
        deadline_at=opportunity.deadline_at if opportunity else None,
        sources=[
            SourceRecord(e.source_type, e.source_url, e.retrieved_at, bool(e.excerpt))
            for e in evidence
        ],
        in_official_register=any(place.registry_id for place in places),
        goal_terms=tuple(field_terms(request.fields)) if request else (),
        signal_year=signal.known_year if signal else None,
        signal_date=signal.date if signal else None,
    )


def _evidence_by_opportunity(
    session: Session, opportunity_ids: Iterable[int]
) -> dict[int, list[Evidence]]:
    ids = sorted(set(opportunity_ids))
    grouped: dict[int, list[Evidence]] = {i: [] for i in ids}
    # A page that shows a colleague or an address of a professor proves nothing about the work.
    about_the_work = (Evidence.contact_id.is_(None), Evidence.contact_channel_id.is_(None))
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        for evidence in session.scalars(
            sa.select(Evidence).where(Evidence.opportunity_id.in_(chunk), *about_the_work)
        ):
            grouped[evidence.opportunity_id].append(evidence)  # type: ignore[index]
    return grouped


def rescore(
    session: Session,
    *,
    campaign_id: int | None = None,
    prospect_ids: Iterable[int] | None = None,
) -> int:
    """Score prospects again from stored data. Returns how many were scored.

    Does not commit: the caller decides the transaction.
    """
    statement = sa.select(Prospect).order_by(Prospect.id)
    if campaign_id is not None:
        statement = statement.where(Prospect.campaign_id == campaign_id)
    if prospect_ids is not None:
        ids = list(set(prospect_ids))
        if not ids:
            return 0
        statement = statement.where(Prospect.id.in_(ids))
    prospects = list(session.scalars(statement))
    evidence = _evidence_by_opportunity(
        session, (p.opportunity_id for p in prospects if p.opportunity_id)
    )
    scorers: dict[int, Scorer] = {}
    now = utcnow()
    for prospect in prospects:
        scorer = scorers.get(prospect.campaign_id)
        if scorer is None:
            campaign = prospect.campaign
            scorer = Scorer(goals_for(campaign), campaign_weights(campaign), now)
            scorers[prospect.campaign_id] = scorer
        found = evidence.get(prospect.opportunity_id, []) if prospect.opportunity_id else []
        if not found and prospect.organization_id:
            found = list(
                session.scalars(
                    sa.select(Evidence).where(
                        Evidence.organization_id == prospect.organization_id,
                        Evidence.contact_channel_id.is_(None),
                    )
                )
            )
        result = scorer.score(
            subject_for(prospect, prospect.opportunity, prospect.organization, found)
        )
        prospect.score_total = result.total
        prospect.score_breakdown = result.breakdown(now)
    session.flush()
    return len(prospects)
