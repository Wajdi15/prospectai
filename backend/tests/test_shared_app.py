"""The tests with the marker `one_app` must not see anything of the test before them."""

from __future__ import annotations

import pytest
import sqlalchemy as sa
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from prospectai.db.models import Contact, Prospect
from prospectai.paths import AppPaths
from prospectai.services.secrets import MemorySecretStore
from tests.conftest import FakeWeb
from tests.direct_data import make_startup

pytestmark = pytest.mark.one_app


@pytest.mark.parametrize("number", [1, 2, 3])
def test_every_test_starts_like_a_new_app(
    client: TestClient, session: Session, app_paths: AppPaths, fake_web: FakeWeb, number: int
) -> None:
    secrets: MemorySecretStore = client.app.state.secret_store  # type: ignore[attr-defined]
    assert session.scalars(sa.select(Contact)).all() == []
    assert not client.get("/api/profile").json().get("full_name")
    assert not (app_paths.results_dir / "left.json").exists()
    assert not app_paths.preferences_file.exists()
    assert (app_paths.exchange_root / "README.md").read_text("utf-8") != "changed"
    assert (fake_web.routes, fake_web.requests, secrets.get("key")) == ({}, [], None)

    assert make_startup(session).id == 1  # the numbers start again as well
    (app_paths.results_dir / "left.json").write_text("{}", "utf-8")
    app_paths.preferences_file.write_text("{}", "utf-8")
    (app_paths.exchange_root / "README.md").write_text("changed", "utf-8")
    fake_web.add("https://acme.example.com", text="page")
    secrets.set("key", f"value {number}")


def test_the_database_of_the_app_is_the_one_that_is_read(
    onboarded: TestClient, session: Session
) -> None:
    prospect = make_startup(session)
    found = onboarded.get(f"/api/prospects/{prospect.id}")
    assert found.status_code == 200
    assert session.scalars(sa.select(Prospect.id)).all() == [prospect.id]
