"""Public sources and optional providers that ProspectAI calls itself.

Every entry is off until the user turns it on in Settings. Facts below were read from each
provider's official documentation on 2026-12-15 (see docs/SOURCES.md); they can change,
which is why no quota number is used in code: the providers' own balance endpoints and
quota errors are the hard stop, and users can add their own lower limit.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from prospectai.db.enums import QuotaPeriod


@dataclass(frozen=True)
class CredentialField:
    name: str
    label: str


@dataclass(frozen=True)
class SourceInfo:
    id: str
    name: str
    kind: Literal["public_source", "provider"]
    purpose: str
    sends: str
    docs_url: str
    credentials: tuple[CredentialField, ...] = ()
    credentials_optional: bool = False
    period: QuotaPeriod = QuotaPeriod.MONTH
    limits: str = ""
    available: bool = True
    unavailable_reason: str | None = None


API_KEY = (CredentialField("api_key", "API key"),)

SOURCES: dict[str, SourceInfo] = {
    s.id: s
    for s in (
        SourceInfo(
            id="websites",
            name="Official websites",
            kind="public_source",
            purpose=(
                "Reads an organization's own contact, imprint and careers pages for published "
                "addresses, business phone numbers, application pages and contact forms."
            ),
            sends="Requests to the organization's own website, identified as ProspectAI.",
            docs_url="https://www.rfc-editor.org/rfc/rfc9309.html",
            period=QuotaPeriod.DAY,
            limits=(
                "Follows robots.txt, reads at most 6 pages per site, one page per second "
                "(or the site's Crawl-delay). Never reads social networks or job sites "
                "whose terms forbid automated access."
            ),
        ),
        SourceInfo(
            id="greenhouse",
            name="Greenhouse job boards",
            kind="public_source",
            purpose="Imports open jobs from a company's public Greenhouse job board.",
            sends="The board name you enter.",
            docs_url="https://docs.greenhouse.io/job-board.html",
            period=QuotaPeriod.DAY,
            limits="No published rate limit; ProspectAI makes 2 requests per board.",
        ),
        SourceInfo(
            id="lever",
            name="Lever job sites",
            kind="public_source",
            purpose="Imports open jobs from a company's public Lever job site.",
            sends="The site name you enter.",
            docs_url="https://github.com/lever/postings-api",
            period=QuotaPeriod.DAY,
            limits="No published rate limit for reading; ProspectAI makes 1 request per site.",
        ),
        SourceInfo(
            id="openalex",
            name="OpenAlex",
            kind="public_source",
            purpose="Identifies universities and research institutes (type, ROR id, website).",
            sends="Institution names you look up.",
            docs_url="https://help.openalex.org/api-reference/authentication",
            credentials=API_KEY,
            credentials_optional=True,
            period=QuotaPeriod.DAY,
            limits=(
                "Works without a key on a small shared daily budget; a free key gives a "
                "larger one. A daily budget error stops all calls until the next day."
            ),
        ),
        SourceInfo(
            id="cordis",
            name="CORDIS (EU research projects)",
            kind="public_source",
            purpose=(
                "Finds EU-funded projects by keyword and the organizations coordinating them, "
                "from the official CORDIS dataset file that you download."
            ),
            sends="Nothing. The file is read on this computer.",
            docs_url=(
                "https://data.europa.eu/data/datasets/"
                "cordis-eu-research-projects-under-horizon-europe-2021-2027"
            ),
            period=QuotaPeriod.DAY,
            limits=(
                "CORDIS's robots.txt does not allow automated downloads of the dataset, so "
                "you download it in your browser. Data licence: CC BY 4.0."
            ),
        ),
        SourceInfo(
            id="companies_house",
            name="Companies House (UK)",
            kind="public_source",
            purpose="Confirms UK companies in the official register and lists active directors.",
            sends="Company names or numbers you look up.",
            docs_url="https://developer.company-information.service.gov.uk/",
            credentials=API_KEY,
            limits="Free key. Up to 600 requests per 5 minutes; ProspectAI stays far below.",
        ),
        SourceInfo(
            id="recherche_entreprises",
            name="Recherche d'entreprises (France)",
            kind="public_source",
            purpose="Confirms French companies in the official register and lists directors.",
            sends="Company names or SIREN numbers you look up.",
            docs_url="https://recherche-entreprises.api.gouv.fr/docs/",
            period=QuotaPeriod.DAY,
            limits=(
                "No key. At most 7 requests per second; ProspectAI makes 1 per second. "
                "Companies that object to commercial prospecting are skipped."
            ),
        ),
        SourceInfo(
            id="hunter",
            name="Hunter",
            kind="provider",
            purpose=(
                "Finds addresses Hunter saw published on public pages for a domain (never "
                "inferred ones), and checks whether an address is deliverable."
            ),
            sends="Organization domains and email addresses you check.",
            docs_url="https://hunter.io/api-documentation/v2",
            credentials=API_KEY,
            limits=(
                "Monthly allowance read from Hunter's account endpoint before every call. "
                "Calls stop when it is used up."
            ),
        ),
        SourceInfo(
            id="verifalia",
            name="Verifalia",
            kind="provider",
            purpose="Checks whether an email address is deliverable.",
            sends="Email addresses you check (kept by Verifalia for 5 minutes).",
            docs_url="https://verifalia.com/developers/email-verifications/creating-jobs",
            credentials=(
                CredentialField("username", "User name (a dedicated Verifalia user)"),
                CredentialField("password", "Password of that user"),
            ),
            period=QuotaPeriod.DAY,
            limits=(
                "Only the daily free credits are used. Verifalia would otherwise spend paid "
                "credit packs automatically, so ProspectAI stops when free credits run out."
            ),
        ),
        SourceInfo(
            id="prospeo",
            name="Prospeo",
            kind="provider",
            purpose="Not supported.",
            sends="Nothing.",
            docs_url="https://prospeo.io/api-docs",
            credentials=API_KEY,
            available=False,
            unavailable_reason=(
                "Prospeo's current API returns emails without the page they were published "
                "on, and its docs do not say whether addresses are built from name patterns. "
                "ProspectAI needs a source for every address and never stores guessed ones, "
                "so it does not use Prospeo."
            ),
        ),
    )
}


def source_info(source_id: str) -> SourceInfo:
    try:
        return SOURCES[source_id]
    except KeyError as exc:
        raise KeyError(source_id) from exc
