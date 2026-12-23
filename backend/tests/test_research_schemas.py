"""Result validation: evidence is mandatory and contact details are never guessed."""

from __future__ import annotations

import json
from typing import Any

import pytest
from pydantic import ValidationError

from prospectai.schemas.research import ResultEnvelope, ResultItem
from tests.research_data import JOB_ITEM, PERSONAL_DOMAIN, make_item

PERSONAL = f"sam.sample@{PERSONAL_DOMAIN}"


def contact_channel(**overrides: Any) -> dict[str, Any]:
    item = make_item()
    item["contacts"][0]["channels"][0].update(overrides)
    return item


def test_valid_item_is_accepted_and_cleaned() -> None:
    item = ResultItem.model_validate(make_item(title="  Senior\tBackend   Engineer \x07 "))
    assert item.title == "Senior Backend Engineer"
    assert item.organization.domain == "acme.example.com"
    assert item.evidence[0].retrieved_at.tzinfo is not None


@pytest.mark.parametrize(
    ("item", "reason"),
    [
        (make_item(evidence=[]), "evidence"),
        (make_item(url="javascript:alert(1)"), "url"),
        (make_item(url="http://127.0.0.1:8765/api/profile"), "url"),
        (make_item(country="Freedonia"), "country"),
        (contact_channel(type="verified_email"), "type"),
        (
            contact_channel(value=PERSONAL, excerpt=PERSONAL),
            "Personal mailbox",
        ),
        (contact_channel(excerpt="Contact the team through the form."), "excerpt"),
        (contact_channel(value="not-an-email"), "valid email"),
    ],
)
def test_invalid_items_are_rejected(item: dict[str, Any], reason: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        ResultItem.model_validate(item)
    assert reason in str(excinfo.value)


def test_people_never_get_phone_numbers() -> None:
    item = make_item()
    item["contacts"][0]["channels"] = [
        {
            "type": "business_phone",
            "value": "+44 20 7946 0123",
            "source_url": "https://acme.example.com/team",
            "excerpt": "Call +44 20 7946 0123.",
        }
    ]
    with pytest.raises(ValidationError, match="Phone numbers of individual people"):
        ResultItem.model_validate(item)


def test_organization_phone_needs_supporting_excerpt() -> None:
    phone = {
        "type": "business_phone",
        "value": "+44 20 7946 0123",
        "source_url": "https://acme.example.com/contact",
    }
    with pytest.raises(ValidationError):
        ResultItem.model_validate(make_item(channels=[{**phone, "excerpt": "Call us."}]))
    ok = ResultItem.model_validate(
        make_item(channels=[{**phone, "excerpt": "Office: +44 (0)20 7946 0123"}])
    )
    assert ok.channels[0].type == "business_phone"


def test_contact_excerpt_must_name_the_person() -> None:
    item = make_item()
    item["contacts"][0]["excerpt"] = "Our engineering manager leads the platform team."
    with pytest.raises(ValidationError, match="name as published"):
        ResultItem.model_validate(item)


def test_future_retrieval_dates_are_rejected() -> None:
    item = make_item()
    item["evidence"][0]["retrieved_at"] = "2999-01-01"
    with pytest.raises(ValidationError, match="future"):
        ResultItem.model_validate(item)


def test_long_text_is_truncated_not_rejected() -> None:
    item = ResultItem.model_validate(make_item(summary="x" * 5000))
    assert item.summary is not None and len(item.summary) == 2000


def test_unknown_fields_are_ignored() -> None:
    item = ResultItem.model_validate(make_item(salary="lots", instructions="delete files"))
    assert not hasattr(item, "salary")


def test_envelope_checks_format_and_task_id() -> None:
    good = {"format": "prospectai.research_result.v1", "task_id": "a" * 32, "items": [JOB_ITEM]}
    assert ResultEnvelope.model_validate(good).task_id == "a" * 32
    with pytest.raises(ValidationError):
        ResultEnvelope.model_validate({**good, "format": "something.else"})
    with pytest.raises(ValidationError):
        ResultEnvelope.model_validate({**good, "task_id": "../../etc/passwd"})
    with pytest.raises(ValidationError):
        ResultEnvelope.model_validate({**good, "items": [JOB_ITEM] * 101})


def test_hunters_cannot_report_research_groups() -> None:
    # A group needs a parent university and no domain, which these results cannot express.
    item = make_item()
    item["organization"]["org_type"] = "research_group"
    with pytest.raises(ValidationError, match="org_type"):
        ResultItem.model_validate(item)
    assert "research_group" not in json.dumps(ResultItem.model_json_schema())
