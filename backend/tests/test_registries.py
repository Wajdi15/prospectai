"""Companies House, Recherche d'entreprises and OpenAlex. All records are fictional."""

from __future__ import annotations

import base64
from datetime import UTC, datetime

import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.models import Contact, Evidence, Organization
from tests.conftest import FakeWeb
from tests.source_data import add_organization, enable

CH = "https://api.company-information.service.gov.uk"
FAKE_KEY = "fictional-companies-house-key"


def serve_companies_house(fake_web: FakeWeb) -> None:
    fake_web.add(
        f"{CH}/search/companies",
        json_body={
            "items": [
                {
                    "company_number": "01234567",
                    "title": "CARGOLINE EXAMPLE LTD",
                    "company_status": "active",
                    "date_of_creation": "2015-03-01",
                }
            ]
        },
    )
    fake_web.add(
        f"{CH}/company/01234567",
        json_body={
            "company_number": "01234567",
            "company_name": "CARGOLINE EXAMPLE LTD",
            "company_status": "active",
        },
    )
    fake_web.add(
        f"{CH}/company/01234567/officers",
        json_body={
            "items": [
                {
                    "name": "SAMPLE, Jordan Alex",
                    "officer_role": "director",
                    "date_of_birth": {"month": 1, "year": 1980},
                    "nationality": "Freedonian",
                    "address": {"locality": "Springfield"},
                },
                {"name": "EXAMPLE, Riley", "officer_role": "director", "resigned_on": "2020-01-01"},
                {"name": "EXAMPLE SECRETARIES LTD", "officer_role": "corporate-secretary"},
            ]
        },
    )


def test_companies_house_two_step_link(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    serve_companies_house(fake_web)
    enable(onboarded, "companies_house", api_key=FAKE_KEY)
    org = add_organization(session, "Cargoline Example Ltd", domain=None, country="GB")

    found = onboarded.post(
        f"/api/organizations/{org}/registry/search", json={"source": "companies_house"}
    )
    assert found.status_code == 200, found.text
    candidate = found.json()["candidates"][0]
    assert candidate["registry_id"] == "01234567" and candidate["name_matches"] is True
    auth = fake_web.requests[0].headers["authorization"]
    assert auth == "Basic " + base64.b64encode(f"{FAKE_KEY}:".encode()).decode()
    assert FAKE_KEY not in fake_web.urls()[0]
    # Nothing is stored before the user picks a candidate.
    session.expire_all()
    assert session.get(Organization, org).registry_id is None

    body = {"source": "companies_house", "registry_id": "01234567"}
    linked = onboarded.post(f"/api/organizations/{org}/registry/link", json=body)
    assert linked.status_code == 200, linked.text
    assert linked.json()["created"] == 1
    session.expire_all()
    organization = session.get(Organization, org)
    assert (organization.registry_source, organization.registry_id) == (
        "companies_house",
        "01234567",
    )
    assert organization.registry_status == "active"
    contacts = session.scalars(sa.select(Contact).where(Contact.organization_id == org)).all()
    assert [(c.full_name, c.role_title, c.is_decision_maker) for c in contacts] == [
        ("Jordan Alex Sample", "Director", True)
    ]
    stored = " ".join(
        str(value)
        for row in session.scalars(sa.select(Evidence)).all()
        for value in (row.excerpt, row.source_url)
    )
    assert "1980" not in stored and "Freedonian" not in stored and "Springfield" not in stored


def test_registry_record_cannot_be_linked_twice(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    serve_companies_house(fake_web)
    enable(onboarded, "companies_house", api_key=FAKE_KEY)
    first = add_organization(session, "Cargoline Example Ltd", domain=None, country="GB")
    second = add_organization(session, "Cargoline Example", domain=None, country="GB")
    body = {"source": "companies_house", "registry_id": "01234567"}
    assert onboarded.post(f"/api/organizations/{first}/registry/link", json=body).status_code == 200
    response = onboarded.post(f"/api/organizations/{second}/registry/link", json=body)
    assert response.status_code == 422
    assert "already linked" in response.json()["detail"]


RECHERCHE = "https://recherche-entreprises.api.gouv.fr/search"
RECHERCHE_RESULTS = {
    "results": [
        {
            "siren": "123456789",
            "nom_complet": "MEDIWELL EXAMPLE",
            "etat_administratif": "A",
            "siege": {"libelle_commune": "Lyon"},
            "statut_diffusion": "O",
            "opposition_diffusion_commerciale": False,
            "dirigeants": [
                {"nom": "SAMPLE", "prenoms": "Sam", "qualite": "Président",
                 "annee_de_naissance": "1975", "nationalite": "Freedonienne"},
                {"nom": "EXAMPLE", "prenoms": "Casey", "qualite": "Commissaire aux comptes"},
                {"denomination": "EXAMPLE AUDIT", "siren": "987654321", "qualite": "Directeur"},
            ],
        },
        {
            "siren": "111111111",
            "nom_complet": "OBJECTING EXAMPLE",
            "opposition_diffusion_commerciale": True,
        },
    ]
}  # fmt: skip


def test_recherche_entreprises_respects_objections(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    fake_web.add(RECHERCHE, json_body=RECHERCHE_RESULTS)
    enable(onboarded, "recherche_entreprises")
    org = add_organization(session, "Mediwell Example", domain=None, country="FR")
    found = onboarded.post(
        f"/api/organizations/{org}/registry/search", json={"source": "recherche_entreprises"}
    ).json()
    assert [c["registry_id"] for c in found["candidates"]] == ["123456789"]
    assert "object" in found["note"]

    body = {"source": "recherche_entreprises", "registry_id": "123456789"}
    assert onboarded.post(f"/api/organizations/{org}/registry/link", json=body).status_code == 200
    names = session.scalars(sa.select(Contact.full_name).where(Contact.organization_id == org))
    assert list(names) == ["Sam Sample"]

    refused = {"source": "recherche_entreprises", "registry_id": "111111111"}
    response = onboarded.post(f"/api/organizations/{org}/registry/link", json=refused)
    assert response.status_code == 422
    assert "prospecting" in response.json()["detail"]


def test_openalex_identifies_research_organizations(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    institution = {
        "id": "https://openalex.org/I999",
        "ror": "https://ror.org/0abcdef12",
        "display_name": "Example University",
        "country_code": "DE",
        "type": "education",
        "homepage_url": "https://uni.example.org",
    }
    fake_web.add("https://api.openalex.org/institutions", json_body={"results": [institution]})
    fake_web.add("https://api.openalex.org/institutions/ror:0abcdef12", json_body=institution)
    enable(onboarded, "openalex")  # works without a key
    org = add_organization(session, "Example University", domain=None, country="DE")
    found = onboarded.post(
        f"/api/organizations/{org}/registry/search", json={"source": "openalex"}
    ).json()
    assert found["candidates"][0]["registry_id"] == "0abcdef12"
    assert "filter=country_code%3Ade" in fake_web.urls()[0]
    body = {"source": "openalex", "registry_id": "0abcdef12"}
    assert onboarded.post(f"/api/organizations/{org}/registry/link", json=body).status_code == 200
    session.expire_all()
    organization = session.get(Organization, org)
    assert organization.org_type == "university"
    assert organization.domain == "uni.example.org"
    detail_evidence = session.scalars(
        sa.select(Evidence).where(Evidence.organization_id == org)
    ).all()
    assert detail_evidence[0].source_url == "https://ror.org/0abcdef12"


def test_openalex_budget_error_blocks_until_tomorrow(
    onboarded: TestClient, session: Session, fake_web: FakeWeb
) -> None:
    fake_web.add("https://api.openalex.org/institutions", status=429, json_body={"error": "x"})
    enable(onboarded, "openalex")
    org = add_organization(session, "Example University", domain=None, country="DE")
    body = {"source": "openalex"}
    assert onboarded.post(f"/api/organizations/{org}/registry/search", json=body).status_code == 429
    calls = len(fake_web.requests)
    assert onboarded.post(f"/api/organizations/{org}/registry/search", json=body).status_code == 429
    assert len(fake_web.requests) == calls  # blocked locally, no new request


def test_name_match_ignores_acronyms_and_linking_words() -> None:
    from prospectai.db.models import Organization as Org
    from prospectai.services.contact_intel import name_matches
    from prospectai.services.sources.registries import RegistryRecord

    def record(name: str) -> RegistryRecord:
        return RegistryRecord(
            source="recherche_entreprises", registry_id="123456789", name=name, country="FR",
            status="active", org_type=None, website=None, page_url="https://example.org/",
            summary="", retrieved_at=datetime.now(UTC),
        )  # fmt: skip

    org = Org(name="Institut Example de Recherche et Informatique SAS", normalized_name="x")
    assert name_matches(org, record("INSTITUT EXAMPLE DE RECHERCHE ET EN INFORMATIQUE (IERI)"))
    assert not name_matches(org, record("Example Research Institute"))
