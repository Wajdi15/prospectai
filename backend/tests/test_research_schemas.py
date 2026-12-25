"""Result validation: evidence is mandatory and contact details are never guessed."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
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


def with_time(where: str, value: Any) -> dict[str, Any]:
    """An item with this time in one of the four places that have one."""
    item = make_item()
    if where in ("posted_at", "deadline_at"):
        item[where] = value
    else:
        item[where][0]["retrieved_at"] = value
    return item


def time_in(item: ResultItem, where: str) -> datetime | None:
    if where in ("posted_at", "deadline_at"):
        return getattr(item, where)
    return getattr(item, where)[0].retrieved_at


TIMES = ["posted_at", "deadline_at", "evidence", "contacts"]


@pytest.mark.parametrize("where", TIMES)
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-12-01", datetime(2026, 12, 1, tzinfo=UTC)),
        # Claude sometimes leaves out the zone.
        ("2026-12-01T10:00:00", datetime(2026, 12, 1, 10, tzinfo=UTC)),
        ("2026-12-01 10:00", datetime(2026, 12, 1, 10, tzinfo=UTC)),
        ("2026-12-01T10:00:00Z", datetime(2026, 12, 1, 10, tzinfo=UTC)),
        ("2026-12-01T23:30:00-05:00", datetime(2026, 12, 2, 4, 30, tzinfo=UTC)),
        # ProspectAI's own sources pass objects.
        (datetime(2026, 12, 1, 10), datetime(2026, 12, 1, 10, tzinfo=UTC)),
    ],
)
def test_every_time_is_read_as_utc(where: str, text: Any, expected: datetime) -> None:
    found = time_in(ResultItem.model_validate(with_time(where, text)), where)
    assert found == expected
    assert found is not None and found.tzinfo is UTC


@pytest.mark.parametrize("where", TIMES)
def test_a_time_that_utc_cannot_express_is_a_normal_error(where: str) -> None:
    with pytest.raises(ValidationError, match="outside the calendar"):
        ResultItem.model_validate(with_time(where, "0001-01-01T00:00:00+14:00"))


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


# --- startups and professors: no job is advertised ------------------------------------------

SIGNAL = {
    "type": "funding",
    "title": "Acme Example raises a seed round",
    "url": "https://news.example.org/acme-seed",
    "date": "2026-12-01",
}
FORM = {
    "type": "contact_form",
    "value": "https://acme.example.com/contact",
    "source_url": "https://acme.example.com/contact",
}


def startup_item(**overrides: Any) -> dict[str, Any]:
    return make_item(kind="startup", signal=SIGNAL, **overrides)


def test_a_startup_has_a_growth_sign_and_a_policy() -> None:
    item = ResultItem.model_validate(
        startup_item(
            channels=[FORM],
            application_policy="page_only",
            application_policy_quote="Please apply\tonly through our careers page.",
            application_policy_url="https://acme.example.com/careers",
        )
    )
    assert item.signal is not None
    assert (item.signal.type.value, str(item.signal.date)) == ("funding", "2026-12-01")
    assert item.channels[0].type == "contact_form"
    assert item.application_policy == "page_only"
    assert item.application_policy_quote == "Please apply only through our careers page."


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("2026-12-01", date(2026, 12, 1)),
        (" 2026-12-01 ", date(2026, 12, 1)),
        # A time counts as the date that is written there, whatever the zone.
        ("2026-12-01T10:00:00Z", date(2026, 12, 1)),
        ("2026-12-01T23:30:00-05:00", date(2026, 12, 1)),
        ("2026-12-01 10:00", date(2026, 12, 1)),
        # Less than a day is no date. The import then says what that means.
        ("", None),
        ("  ", None),
        ("2026-12", None),
        ("2026", None),
    ],
)
def test_date_of_a_sign(text: str, expected: date | None) -> None:
    item = ResultItem.model_validate(startup_item() | {"signal": {**SIGNAL, "date": text}})
    assert item.signal is not None and item.signal.date == expected


def test_a_professor_has_a_group_and_work_from_a_year() -> None:
    work = {"type": "publication", "title": "Query planning", "url": SIGNAL["url"], "year": 2026}
    group = {"name": " Data Systems  Group", "url": "https://cs.example.org/data-systems"}
    item = ResultItem.model_validate(make_item(kind="professor", signal=work, group=group))
    assert item.signal is not None and item.group is not None
    assert (item.signal.year, item.signal.date) == (2026, None)
    assert item.group.name == "Data Systems Group"


def test_all_of_it_is_optional() -> None:
    # What is missing is reported by the import, with a reason the user understands.
    for kind in ("job", "startup", "professor"):
        item = ResultItem.model_validate(make_item(kind=kind))
        assert (item.signal, item.group, item.application_policy) == (None, None, None)
        assert (item.application_policy_quote, item.application_policy_url) == (None, None)
    undated = ResultItem.model_validate(make_item(kind="startup", signal={**SIGNAL, "date": None}))
    assert undated.signal is not None and undated.signal.date is None


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"signal": {**SIGNAL, "type": "rumour"}}, "signal.type"),
        ({"signal": {**SIGNAL, "title": " "}}, "signal.title"),
        ({"signal": {**SIGNAL, "title": "x" * 301}}, "signal.title"),
        ({"signal": {**SIGNAL, "url": "http://localhost/news"}}, "signal.url"),
        ({"signal": {**SIGNAL, "date": "last week"}}, "signal.date"),
        ({"signal": {**SIGNAL, "date": "2026-02-30"}}, "signal.date"),
        ({"signal": {**SIGNAL, "date": "2026-02-30T10:00:00Z"}}, "signal.date"),
        ({"signal": {**SIGNAL, "date": "2026-12-01 to 2026-12-03"}}, "signal.date"),
        ({"signal": {**SIGNAL, "year": 1899}}, "signal.year"),
        ({"signal": {**SIGNAL, "year": 20261}}, "signal.year"),
        ({"group": {"name": "Data Systems Group"}}, "group.url"),
        ({"group": {"name": "x" * 301, "url": SIGNAL["url"]}}, "group.name"),
        ({"application_policy": "maybe"}, "application_policy"),
        ({"application_policy_url": "ftp://example.com/jobs"}, "application_policy_url"),
        ({"channels": [{**FORM, "value": "http://127.0.0.1/contact"}]}, "channels.0"),
        ({"channels": [{**FORM, "value": "write to us"}]}, "channels.0"),
    ],
)
def test_wrong_details_are_rejected(overrides: dict[str, Any], reason: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        ResultItem.model_validate({**startup_item(), **overrides})
    assert reason in str(excinfo.value)


def test_a_long_policy_quote_is_cut() -> None:
    item = ResultItem.model_validate(startup_item(application_policy_quote="x" * 5000))
    assert item.application_policy_quote is not None
    assert len(item.application_policy_quote) == 1000


@pytest.mark.parametrize("kind", ["job", "client", "research"])
def test_other_results_are_read_as_before(kind: str) -> None:
    # Keys with these names were ignored, so nonsense in them must not reject the item now.
    extra = {"signal": "hiring", "group": 7, "application_policy": "ask Sam"}
    item = ResultItem.model_validate(make_item(kind=kind, application_policy_url="-", **extra))
    assert (item.signal, item.group, item.application_policy) == (None, None, None)
    # And a contact form was never a channel for them.
    with pytest.raises(ValidationError, match="only collected for startups and professors"):
        ResultItem.model_validate(make_item(kind=kind, channels=[FORM]))
    item_with_person = make_item(kind=kind)
    item_with_person["contacts"][0]["channels"] = [FORM]
    with pytest.raises(ValidationError, match="only collected for startups and professors"):
        ResultItem.model_validate(item_with_person)


@pytest.mark.parametrize("kind", [None, 7, ["startup"], {"a": 1}])
def test_a_kind_of_the_wrong_type_is_a_normal_error(kind: Any) -> None:
    with pytest.raises(ValidationError, match="kind"):
        ResultItem.model_validate(make_item(kind=kind, signal="hiring"))
