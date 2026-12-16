"""Helpers for source and provider tests. Every name, domain and number is fictional."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.models import Organization
from prospectai.services.normalize import normalize_name


def enable(client: TestClient, source: str, cap: int | None = None, **credentials: str) -> None:
    if credentials:
        response = client.put(f"/api/sources/{source}/credentials", json={"values": credentials})
        assert response.status_code == 204, response.text
    body = {"enabled": True, "max_requests_per_period": cap}
    response = client.put(f"/api/sources/{source}/settings", json=body)
    assert response.status_code == 204, response.text


def add_organization(
    session: Session,
    name: str = "Acme Example GmbH",
    *,
    domain: str | None = "acme.example.com",
    country: str | None = "DE",
    demo: bool = False,
) -> int:
    organization = Organization(
        name=name,
        normalized_name=normalize_name(name, strip_legal_suffix=True),
        domain=domain,
        website_url=f"https://www.{domain}/" if domain else None,
        country=country,
        is_demo=demo,
    )
    session.add(organization)
    session.commit()
    return organization.id
