"""Contact eligibility, country rules and the do-not-contact list."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response, status

from prospectai.api.deps import PathsDep, SessionDep
from prospectai.db.models import Prospect, SuppressionEntry
from prospectai.paths import AppPaths
from prospectai.schemas.drafts import (
    ChannelEligibilityOut,
    EligibilityOut,
    OpenMessageOut,
    OutreachSettingsIn,
    PersonOut,
    RuleRow,
    RulesOut,
    SuppressionIn,
    SuppressionOut,
)
from prospectai.services import direct, eligibility
from prospectai.services.contact_order import person_rank, rank_label
from prospectai.services.drafts import open_draft
from prospectai.services.outreach_rules import (
    DEFAULT_RULES,
    DEFAULT_RULES_REVIEWED,
    OUTCOME_LABELS,
    REQUIREMENT_LABELS,
    CountryRule,
    country_name,
    effective_rule,
    valid_country,
)
from prospectai.services.preferences import load_preferences, save_preferences
from prospectai.services.profile_service import ProfileService
from prospectai.services.suppression import (
    SuppressionError,
    active_entries,
    add_entry,
    entry_label,
)

router = APIRouter(prefix="/api/outreach", tags=["outreach"])


def _recheck_all(session: SessionDep, paths: AppPaths) -> None:
    eligibility.recheck(session, ProfileService(session).get(), load_preferences(paths).outreach)
    session.commit()


@router.get("/prospects/{prospect_id}/eligibility", response_model=EligibilityOut)
def prospect_eligibility(prospect_id: int, session: SessionDep, paths: PathsDep) -> EligibilityOut:
    prospect = session.get(Prospect, prospect_id)
    if prospect is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Prospect not found.")
    checker = eligibility.EligibilityChecker(
        session, ProfileService(session).get(), load_preferences(paths).outreach
    )
    result = checker.check(prospect)
    eligibility.store(prospect, result, checker.now)
    session.commit()
    ranks = {
        p.id: person_rank(prospect.kind, p.role_title, p.organization.name) for p in result.people
    }
    listed = result.do_not_contact
    can_be = {contact_id: listing.can_be for contact_id, listing in listed.items()}
    channels = []
    for item in result.channels:
        draft = open_draft(session, prospect.id, item.channel.id)
        channels.append(
            ChannelEligibilityOut(
                channel_id=item.channel.id,
                contact_id=item.contact.id if item.contact else None,
                contact_name=item.contact.full_name if item.contact else None,
                contact_role=item.contact.role_title if item.contact else None,
                do_not_contact=bool(item.contact and item.contact.id in listed),
                do_not_contact_reason=can_be.get(item.contact.id) if item.contact else None,
                channel_type=item.channel.channel_type,
                value=item.channel.value,
                source_url=item.channel.source_url,
                rank=item.rank,
                rank_label=item.rank_label,
                status=item.status,
                form=item.form,
                reasons=item.reasons,
                requirements=item.requirements,
                open_draft_id=draft.id if draft else None,
                is_demo=item.channel.is_demo,
            )
        )
    message = direct.open_message(session, prospect)
    return EligibilityOut(
        prospect_id=prospect.id,
        purpose=result.purpose,
        status=result.status,
        reasons=result.reasons,
        checked_at=checker.now,
        channels=channels,
        suggested_channel_id=result.suggested_channel_id,
        greets=result.suggested.greeted_name if result.suggested else None,
        people=[
            PersonOut(
                name=person.full_name,
                role=person.role_title,
                source_url=direct.person_source(session, prospect.kind, person),
                rank=ranks[person.id],
                rank_label=rank_label(prospect.kind, ranks[person.id]),
                do_not_contact=person.id in listed,
                do_not_contact_reason=can_be.get(person.id),
            )
            for person in result.people
        ],
        open_message=OpenMessageOut.model_validate(message) if message else None,
    )


def _rules_out(paths: AppPaths) -> RulesOut:
    outreach = load_preferences(paths).outreach
    countries = sorted(set(DEFAULT_RULES) | set(outreach.rules), key=country_name)
    return RulesOut(
        reviewed=DEFAULT_RULES_REVIEWED.isoformat(),
        client_cooldown_days=outreach.client_cooldown_days,
        direct_cooldown_days=outreach.direct_cooldown_days,
        outcomes=OUTCOME_LABELS,
        requirements=REQUIREMENT_LABELS,
        rules=[
            RuleRow(
                country=code,
                country_name=country_name(code),
                default=DEFAULT_RULES[code].rule if code in DEFAULT_RULES else None,
                sources=list(DEFAULT_RULES[code].sources) if code in DEFAULT_RULES else [],
                override=outreach.rules.get(code),
                effective=effective_rule(code, outreach.rules),
            )
            for code in countries
        ],
    )


@router.get("/rules", response_model=RulesOut)
def get_rules(paths: PathsDep) -> RulesOut:
    return _rules_out(paths)


@router.put("/rules/{country}", response_model=RulesOut)
def set_rule(country: str, rule: CountryRule, session: SessionDep, paths: PathsDep) -> RulesOut:
    try:
        code = valid_country(country)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    preferences = load_preferences(paths)
    preferences.outreach.rules[code] = rule
    save_preferences(paths, preferences)
    _recheck_all(session, paths)
    return _rules_out(paths)


@router.delete("/rules/{country}", response_model=RulesOut)
def reset_rule(country: str, session: SessionDep, paths: PathsDep) -> RulesOut:
    preferences = load_preferences(paths)
    if preferences.outreach.rules.pop(country.strip().upper(), None) is not None:
        save_preferences(paths, preferences)
        _recheck_all(session, paths)
    return _rules_out(paths)


@router.put("/settings", response_model=RulesOut)
def update_settings(body: OutreachSettingsIn, session: SessionDep, paths: PathsDep) -> RulesOut:
    preferences = load_preferences(paths)
    preferences.outreach.client_cooldown_days = body.client_cooldown_days
    if body.direct_cooldown_days is not None:
        preferences.outreach.direct_cooldown_days = body.direct_cooldown_days
    save_preferences(paths, preferences)
    _recheck_all(session, paths)
    return _rules_out(paths)


def _suppression_out(session: SessionDep, entry: SuppressionEntry) -> SuppressionOut:
    return SuppressionOut(
        id=entry.id,
        kind=entry.kind,
        value=entry.value_normalized,
        label=entry_label(session, entry),
        reason=entry.reason,
        expires_at=entry.expires_at,
        created_at=entry.created_at,
    )


@router.get("/suppression", response_model=list[SuppressionOut])
def list_suppression(session: SessionDep) -> list[SuppressionOut]:
    return [_suppression_out(session, entry) for entry in active_entries(session)]


@router.post("/suppression", response_model=SuppressionOut, status_code=status.HTTP_201_CREATED)
def add_suppression(body: SuppressionIn, session: SessionDep, paths: PathsDep) -> SuppressionOut:
    try:
        entry = add_entry(session, body.kind, body.value, body.reason, body.expires_at)
    except SuppressionError as exc:
        session.rollback()
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    _recheck_all(session, paths)
    return _suppression_out(session, entry)


@router.delete("/suppression/{entry_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_suppression(entry_id: int, session: SessionDep, paths: PathsDep) -> Response:
    entry = session.get(SuppressionEntry, entry_id)
    if entry is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Entry not found.")
    session.delete(entry)
    session.flush()
    _recheck_all(session, paths)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
