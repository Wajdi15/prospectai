"""Official registries: UK Companies House, French Recherche d'entreprises, and OpenAlex
(for universities and research institutes).

Lookups are two steps: `search` returns candidates, and the user picks one before
anything is stored. People are kept only by name and professional role; birth dates,
nationality and addresses are never read into ProspectAI.

* Companies House: https://developer-specs.company-information.service.gov.uk/
* Recherche d'entreprises: https://recherche-entreprises.api.gouv.fr/docs/
* OpenAlex: https://help.openalex.org/api-reference/institutions
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from prospectai.db.enums import OrganizationType
from prospectai.services.http_client import FetchResult, HttpError, SafeHttpClient
from prospectai.services.normalize import InvalidUrlError, clean_text, validate_public_url
from prospectai.services.sources.quota import QuotaExhaustedError, SourceError

COMPANIES_HOUSE_API = "https://api.company-information.service.gov.uk"
COMPANIES_HOUSE_PAGE = "https://find-and-update.company-information.service.gov.uk/company"
RECHERCHE_API = "https://recherche-entreprises.api.gouv.fr/search"
ANNUAIRE_PAGE = "https://annuaire-entreprises.data.gouv.fr"
OPENALEX_API = "https://api.openalex.org/institutions"

CH_PERSON_ROLES = {
    "director": "Director",
    "llp-designated-member": "Designated member",
    "llp-member": "Member",
    "managing-officer": "Managing officer",
}
FR_NON_DECISION_ROLES = re.compile(r"commissaire aux comptes", re.IGNORECASE)
OPENALEX_TYPES = {
    "education": OrganizationType.UNIVERSITY,
    "facility": OrganizationType.RESEARCH_INSTITUTE,
    "government": OrganizationType.PUBLIC_BODY,
    "nonprofit": OrganizationType.NONPROFIT,
    "company": OrganizationType.COMPANY,
}
MAX_PEOPLE = 10


@dataclass(frozen=True)
class RegistryPerson:
    full_name: str
    role: str
    is_decision_maker: bool


@dataclass
class RegistryRecord:
    source: str
    registry_id: str
    name: str
    country: str
    status: str | None
    org_type: OrganizationType | None
    website: str | None
    page_url: str
    summary: str
    retrieved_at: datetime
    people: list[RegistryPerson] = field(default_factory=list)
    people_url: str | None = None
    note: str | None = None


def _get(
    http: SafeHttpClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    auth: tuple[str, str] | None = None,
    min_interval: float = 1.0,
) -> FetchResult:
    try:
        return http.get(
            url,
            params=params,
            auth=auth,
            allow_http=False,
            follow_redirects=False,
            min_interval=min_interval,
        )
    except HttpError as exc:
        raise SourceError(str(exc)) from exc


def _check(result: FetchResult, name: str) -> Any:
    if result.status_code == 401:
        raise SourceError(f"{name} rejected the API key. Check it in Settings.")
    if result.status_code == 429:
        raise QuotaExhaustedError(f"{name} says its request limit is reached. Try again later.")
    if result.status_code == 404:
        return None
    if not result.ok:
        raise SourceError(f"{name} answered with HTTP {result.status_code}.")
    try:
        return result.json()
    except HttpError as exc:
        raise SourceError(f"{name} returned an unreadable answer.") from exc


def _website(value: Any) -> str | None:
    if not value:
        return None
    url = str(value).strip()
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    try:
        return validate_public_url(url)
    except InvalidUrlError:
        return None


# --- Companies House --------------------------------------------------------------------


def _ch_person_name(raw: str) -> str:
    """'EXAMPLE, Alex James' -> 'Alex James Example'."""
    surname, _, forenames = raw.partition(",")
    parts = [forenames.strip(), surname.strip().title()]
    return clean_text(" ".join(p for p in parts if p))[:200]


class CompaniesHouse:
    name = "Companies House"

    def __init__(self, http: SafeHttpClient, api_key: str) -> None:
        self.http = http
        self.auth = (api_key, "")

    def search(self, query: str) -> list[RegistryRecord]:
        result = _get(
            self.http,
            f"{COMPANIES_HOUSE_API}/search/companies",
            params={"q": query[:160], "items_per_page": 5},
            auth=self.auth,
            min_interval=0.6,
        )
        data = _check(result, self.name) or {}
        return [
            self._record(item, result.retrieved_at)
            for item in data.get("items") or []
            if item.get("company_number")
        ]

    def fetch(self, company_number: str) -> RegistryRecord | None:
        number = company_number.strip().upper()
        if not re.fullmatch(r"[A-Z0-9]{8}", number):
            raise SourceError("A UK company number has 8 letters or digits.")
        result = _get(
            self.http, f"{COMPANIES_HOUSE_API}/company/{number}", auth=self.auth, min_interval=0.6
        )
        profile = _check(result, self.name)
        if profile is None:
            return None
        record = self._record(profile, result.retrieved_at)
        officers = _get(
            self.http,
            f"{COMPANIES_HOUSE_API}/company/{number}/officers",
            params={"items_per_page": 35},
            auth=self.auth,
            min_interval=0.6,
        )
        for officer in (_check(officers, self.name) or {}).get("items") or []:
            role = CH_PERSON_ROLES.get(str(officer.get("officer_role")))
            if role is None or officer.get("resigned_on") or not officer.get("name"):
                continue
            record.people.append(RegistryPerson(_ch_person_name(officer["name"]), role, True))
            if len(record.people) >= MAX_PEOPLE:
                break
        record.people_url = f"{record.page_url}/officers"
        return record

    def _record(self, item: dict[str, Any], retrieved_at: datetime) -> RegistryRecord:
        number = str(item.get("company_number")).upper()
        name = clean_text(str(item.get("title") or item.get("company_name") or number))[:300]
        status = str(item.get("company_status") or "") or None
        created = item.get("date_of_creation")
        summary = f"{name}, company number {number}" + (f", status {status}" if status else "")
        if created:
            summary += f", incorporated {created}"
        return RegistryRecord(
            source="companies_house",
            registry_id=number,
            name=name,
            country="GB",
            status=status,
            org_type=OrganizationType.COMPANY,
            website=None,
            page_url=f"{COMPANIES_HOUSE_PAGE}/{number}",
            summary=summary + ".",
            retrieved_at=retrieved_at,
        )


# --- Recherche d'entreprises ---------------------------------------------------------------


class RechercheEntreprises:
    name = "Recherche d'entreprises"

    def __init__(self, http: SafeHttpClient) -> None:
        self.http = http

    def _query(self, query: str) -> tuple[list[dict[str, Any]], datetime]:
        result = _get(self.http, RECHERCHE_API, params={"q": query[:160], "per_page": 5, "page": 1})
        data = _check(result, self.name) or {}
        return list(data.get("results") or []), result.retrieved_at

    def search(self, query: str) -> tuple[list[RegistryRecord], int]:
        """Candidates, and how many were skipped because they object to prospecting."""
        results, retrieved_at = self._query(query)
        allowed = [r for r in results if not r.get("opposition_diffusion_commerciale")]
        return (
            [self._record(r, retrieved_at, with_people=False) for r in allowed if r.get("siren")],
            len(results) - len(allowed),
        )

    def fetch(self, siren: str) -> RegistryRecord | None:
        siren = siren.strip().replace(" ", "")
        if not re.fullmatch(r"\d{9}", siren):
            raise SourceError("A SIREN number has 9 digits.")
        results, retrieved_at = self._query(siren)
        match = next((r for r in results if r.get("siren") == siren), None)
        if match is None:
            return None
        if match.get("opposition_diffusion_commerciale"):
            raise SourceError(
                "This company objects to the reuse of its data for commercial prospecting. "
                "ProspectAI does not store it."
            )
        return self._record(match, retrieved_at, with_people=True)

    def _record(
        self, item: dict[str, Any], retrieved_at: datetime, *, with_people: bool
    ) -> RegistryRecord:
        siren = str(item["siren"])
        name = clean_text(str(item.get("nom_complet") or item.get("nom_raison_sociale") or siren))
        state = {"A": "active", "C": "closed"}.get(str(item.get("etat_administratif")))
        town = clean_text(str((item.get("siege") or {}).get("libelle_commune") or ""))
        summary = f"{name}, SIREN {siren}" + (f", {state}" if state else "")
        if town:
            summary += f", head office in {town}"
        record = RegistryRecord(
            source="recherche_entreprises",
            registry_id=siren,
            name=name[:300],
            country="FR",
            status=state,
            org_type=OrganizationType.COMPANY,
            website=None,
            page_url=f"{ANNUAIRE_PAGE}/entreprise/{siren}",
            summary=summary + ".",
            retrieved_at=retrieved_at,
            people_url=f"{ANNUAIRE_PAGE}/dirigeants/{siren}",
        )
        if not with_people:
            return record
        if item.get("statut_diffusion") not in (None, "O"):
            record.note = "Directors are not stored: the company's data is only partly public."
            return record
        for person in item.get("dirigeants") or []:
            if not isinstance(person, dict) or person.get("denomination") or not person.get("nom"):
                continue
            full = clean_text(f"{person.get('prenoms') or ''} {person.get('nom')}")
            role = clean_text(str(person.get("qualite") or "Dirigeant"))[:200]
            if "PROTÉGÉ" in full.upper() or FR_NON_DECISION_ROLES.search(role):
                continue
            record.people.append(RegistryPerson(full.title()[:200], role, True))
            if len(record.people) >= MAX_PEOPLE:
                break
        return record


# --- OpenAlex -------------------------------------------------------------------------------


class OpenAlex:
    name = "OpenAlex"

    def __init__(self, http: SafeHttpClient, api_key: str | None = None) -> None:
        self.http = http
        self.api_key = api_key

    def _params(self, **params: Any) -> dict[str, Any]:
        return {**params, **({"api_key": self.api_key} if self.api_key else {})}

    def search(self, query: str, country: str | None = None) -> list[RegistryRecord]:
        params = self._params(search=query[:160], per_page=5)
        if country:
            params["filter"] = f"country_code:{country.lower()}"
        result = _get(self.http, OPENALEX_API, params=params, min_interval=0.2)
        data = _check(result, self.name) or {}
        records = [self._record(item, result.retrieved_at) for item in data.get("results") or []]
        return [r for r in records if r is not None]

    def fetch(self, ror_id: str) -> RegistryRecord | None:
        ror_id = ror_id.strip().lower()
        if not re.fullmatch(r"0[a-z0-9]{6}\d{2}", ror_id):
            raise SourceError("Not a valid ROR id.")
        result = _get(
            self.http, f"{OPENALEX_API}/ror:{ror_id}", params=self._params(), min_interval=0.2
        )
        item = _check(result, self.name)
        return self._record(item, result.retrieved_at) if item else None

    def _record(self, item: dict[str, Any], retrieved_at: datetime) -> RegistryRecord | None:
        ror = str(item.get("ror") or "")
        match = re.search(r"ror\.org/(0[a-z0-9]{6}\d{2})$", ror)
        country = str(item.get("country_code") or "").upper()
        if not match or len(country) != 2:
            return None
        name = clean_text(str(item.get("display_name") or ""))[:300]
        kind = str(item.get("type") or "other")
        return RegistryRecord(
            source="ror",
            registry_id=match.group(1),
            name=name,
            country=country,
            status=None,
            org_type=OPENALEX_TYPES.get(kind, OrganizationType.OTHER),
            website=_website(item.get("homepage_url")),
            page_url=f"https://ror.org/{match.group(1)}",
            summary=f"{name} ({kind}, {country}), ROR {match.group(1)}, listed in OpenAlex.",
            retrieved_at=retrieved_at,
        )
