"""Country rules for unsolicited client messages (contact eligibility).

These rules only cover messages that offer the user's services to an organization that did
not ask for them. Applications and inquiries about published openings are not marketing and
do not depend on these rules.

The defaults were read from official sources on DEFAULT_RULES_REVIEWED and are listed with
those sources in docs/OUTREACH.md. They are a starting point, not legal advice: laws change
and details matter. Every rule can be replaced in Settings, and a country without a rule
means "unknown", so ProspectAI writes no draft.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from prospectai.countries import COUNTRIES, normalize_country


class RuleOutcome(StrEnum):
    ALLOWED = "allowed"  # no prior consent needed (the message may still need requirements)
    CONSENT = "consent"  # prior consent needed: ProspectAI does not draft
    REVIEW = "review"  # depends on facts ProspectAI cannot check: no draft until you decide
    UNKNOWN = "unknown"


class Requirement(StrEnum):
    """Something a message must contain. Templates add these; Claude drafts get them appended."""

    IDENTIFY_SENDER = "identify_sender"
    OPT_OUT = "opt_out"
    POSTAL_ADDRESS = "postal_address"
    ADDRESS_SOURCE = "address_source"
    AD_NOTICE = "ad_notice"


REQUIREMENT_LABELS = {
    Requirement.IDENTIFY_SENDER: "Say who you are",
    Requirement.OPT_OUT: "Offer an easy way to refuse further messages",
    Requirement.POSTAL_ADDRESS: "Include your postal address",
    Requirement.ADDRESS_SOURCE: "Say where you found the address",
    Requirement.AD_NOTICE: "Say clearly that the message is an advertisement",
}

OUTCOME_LABELS = {
    RuleOutcome.ALLOWED: "Allowed without prior consent",
    RuleOutcome.CONSENT: "Needs prior consent",
    RuleOutcome.REVIEW: "Depends on the case",
    RuleOutcome.UNKNOWN: "Unknown",
}


class CountryRule(BaseModel):
    """What applies to an unsolicited client email for one country."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    # A generic address of an organization, such as info@ or contact@.
    organizational: RuleOutcome
    # A named person's work address, published by the organization.
    named: RuleOutcome
    requirements: tuple[Requirement, ...] = ()
    # "Allowed" then applies only to organizations linked to this official company register
    # (for example sole traders and partnerships are treated differently in the UK).
    company_register: Literal["companies_house"] | None = None
    note: str = Field("", max_length=600)

    @field_validator("requirements")
    @classmethod
    def _unique(cls, value: tuple[Requirement, ...]) -> tuple[Requirement, ...]:
        return tuple(dict.fromkeys(value))


@dataclass(frozen=True)
class DefaultRule:
    rule: CountryRule
    sources: tuple[str, ...]


DEFAULT_RULES_REVIEWED = date(2026, 12, 21)

# Register numbers that belong to partnerships, not companies.
PARTNERSHIP_PREFIXES = {"companies_house": ("LP", "SL", "NL")}

_A = RuleOutcome.ALLOWED
_C = RuleOutcome.CONSENT
_R = RuleOutcome.REVIEW
_ID = Requirement.IDENTIFY_SENDER
_OPT = Requirement.OPT_OUT
_SRC = Requirement.ADDRESS_SOURCE
_POST = Requirement.POSTAL_ADDRESS
_AD = Requirement.AD_NOTICE


def _rule(
    org: RuleOutcome,
    named: RuleOutcome,
    req: tuple[Requirement, ...],
    note: str,
    *sources: str,
    register: Literal["companies_house"] | None = None,
) -> DefaultRule:
    return DefaultRule(
        CountryRule(
            organizational=org,
            named=named,
            requirements=req,
            company_register=register,
            note=note,
        ),
        sources,
    )


# Read on DEFAULT_RULES_REVIEWED. Sources and reasoning: docs/OUTREACH.md.
DEFAULT_RULES: dict[str, DefaultRule] = {
    "FR": _rule(
        _A,
        _A,
        (_ID, _OPT, _SRC),
        "For a person's work address, the offer must relate to their job. The CNIL page "
        "does not cover sole traders.",
        "https://www.cnil.fr/fr/la-prospection-commerciale-par-courrier-electronique",
    ),
    "DE": _rule(
        _C,
        _C,
        (_ID, _OPT),
        "Email advertising needs prior express consent, with no exception for businesses.",
        "https://www.gesetze-im-internet.de/uwg_2004/__7.html",
    ),
    "GB": _rule(
        _A,
        _A,
        (_ID, _OPT, _SRC),
        "Allowed for incorporated companies. Sole traders and partnerships need consent, so "
        "the organization must be linked to its Companies House record.",
        "https://www.legislation.gov.uk/uksi/2003/2426/regulation/22",
        "https://www.legislation.gov.uk/uksi/2003/2426/regulation/23",
        "https://www.legislation.gov.uk/uksi/2003/2426/regulation/2",
        register="companies_house",
    ),
    "US": _rule(
        _A,
        _A,
        (_ID, _OPT, _POST, _AD),
        "CAN-SPAM has no exception for business email. Honour refusals within 10 business days.",
        "https://www.ftc.gov/business-guidance/resources/can-spam-act-compliance-guide-business",
    ),
    "CA": _rule(
        _R,
        _R,
        (_ID, _OPT, _POST),
        "Implied consent only if the address was conspicuously published without a statement "
        "refusing unsolicited messages, and the message is relevant to the person's role.",
        "https://ised-isde.canada.ca/site/canada-anti-spam-legislation/en/getting-consent-send-email",
    ),
    "IE": _rule(
        _A,
        _R,
        (_ID, _OPT, _SRC),
        "Businesses may be emailed until they ask you to stop. Named employees and sole "
        "traders could not be confirmed from an official source.",
        "https://www.dataprotection.ie/en/faqs/direct-marketing/can-my-mobile-phone-be-targeted-marketing-phone-calls",
    ),
    "NL": _rule(
        _C,
        _C,
        (_ID, _OPT),
        "Unsolicited email to businesses needs prior consent.",
        "https://www.acm.nl/nl/verkoop-aan-consumenten/reclame-en-verleiden/spam-voorkomen-uw-reclame",
    ),
    "BE": _rule(
        _A,
        _C,
        (_ID, _OPT, _SRC),
        "Allowed only to impersonal addresses of legal persons (such as info@). Named work "
        "addresses count as personal addresses.",
        "https://www.ejustice.just.fgov.be/eli/arrete/2003/04/04/2003011238/justel",
    ),
    "ES": _rule(
        _C,
        _C,
        (_ID, _OPT),
        "Promotional email needs prior request or consent, also for businesses.",
        "https://www.boe.es/buscar/act.php?id=BOE-A-2002-13758",
    ),
    "IT": _rule(
        _C,
        _C,
        (_ID, _OPT),
        "Consent only, also for legal persons and addresses from professional listings.",
        "https://www.garanteprivacy.it/web/guest/home/docweb/-/docweb-display/docweb/10197559",
    ),
    "CH": _rule(
        _R,
        _R,
        (_ID, _OPT),
        "The law targets mass advertising without consent. Whether one individual email counts "
        "is not stated in the official sources read.",
        "https://www.bakom.admin.ch/de/wann-ist-der-massenversand-erlaubt",
    ),
    "AU": _rule(
        _R,
        _R,
        (_ID, _OPT),
        "Inferred consent only for a conspicuously published work address without a "
        "statement refusing unsolicited messages, and a message relevant to the person's work.",
        "https://business.gov.au/marketing-and-advertising/promoting-your-business-by-email-or-text-messages",
    ),
}


def valid_country(code: str) -> str:
    try:
        return normalize_country(code)
    except ValueError:
        raise ValueError("Use a two-letter ISO country code.") from None


def country_name(code: str) -> str:
    return COUNTRIES.get(code, code)


def effective_rule(country: str, overrides: dict[str, CountryRule]) -> CountryRule | None:
    if country in overrides:
        return overrides[country]
    default = DEFAULT_RULES.get(country)
    return default.rule if default else None
