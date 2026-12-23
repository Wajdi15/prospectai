"""Model constraints, using fictional records only."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError, StatementError
from sqlalchemy.orm import Session

from prospectai.db import models as m
from prospectai.db.enums import (
    ActivityKind,
    CampaignKind,
    ChannelType,
    FactKind,
    FactSource,
    ProspectKind,
    QuotaPeriod,
    ResearchAgent,
    ResearchMode,
    SourceType,
    SuppressionKind,
)
from prospectai.db.migrate import upgrade_to_head
from prospectai.db.session import create_db_engine, make_session_factory

NOW = datetime(2026, 1, 15, 9, 30, tzinfo=UTC)


@pytest.fixture
def session(tmp_path: Path) -> Iterator[Session]:
    engine = create_db_engine(tmp_path / "test.sqlite3")
    upgrade_to_head(engine)
    with make_session_factory(engine)() as db:
        yield db
    engine.dispose()


@pytest.fixture
def campaign(session: Session) -> m.Campaign:
    profile = m.UserProfile(display_name="Alex Example", is_demo=True)
    campaign = m.Campaign(profile=profile, name="Demo jobs", kind=CampaignKind.JOB, is_demo=True)
    session.add(campaign)
    session.commit()
    return campaign


def test_all_tables_exist(session: Session) -> None:
    tables = set(sa.inspect(session.get_bind()).get_table_names())
    assert {model.__tablename__ for model in m.ALL_MODELS} <= tables
    assert len(m.ALL_MODELS) == 17


def test_foreign_keys_are_enforced(session: Session) -> None:
    session.add(m.Campaign(profile_id=9999, name="Orphan", kind=CampaignKind.JOB))
    with pytest.raises(IntegrityError):
        session.commit()


def test_timestamps_are_utc_aware(session: Session, campaign: m.Campaign) -> None:
    session.expire_all()
    loaded = session.get(m.Campaign, campaign.id)
    assert loaded is not None
    assert loaded.created_at.tzinfo is UTC


def test_naive_datetimes_are_rejected(session: Session, campaign: m.Campaign) -> None:
    session.add(m.Activity(campaign_id=campaign.id, kind="note", occurred_at=datetime(2026, 1, 1)))
    with pytest.raises(StatementError):
        session.commit()


def test_score_must_be_between_0_and_100(session: Session, campaign: m.Campaign) -> None:
    session.add(
        m.Prospect(campaign=campaign, kind=ProspectKind.JOB, dedupe_key="k1", score_total=101)
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_prospects_are_deduplicated_per_campaign(session: Session, campaign: m.Campaign) -> None:
    session.add_all(
        [
            m.Prospect(campaign=campaign, kind=ProspectKind.JOB, dedupe_key="same"),
            m.Prospect(campaign=campaign, kind=ProspectKind.JOB, dedupe_key="same"),
        ]
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_enum_values_are_checked_in_the_database(session: Session, campaign: m.Campaign) -> None:
    with pytest.raises((IntegrityError, StatementError, LookupError)):
        session.execute(
            sa.text(
                "INSERT INTO prospects (campaign_id, kind, dedupe_key, status, eligibility_status,"
                " eligibility_reasons, is_demo, created_at, updated_at)"
                " VALUES (:c, 'invented', 'x', 'new', 'unknown', '[]', 1, :t, :t)"
            ),
            {"c": campaign.id, "t": "2026-01-15 09:30:00"},
        )
        session.commit()


def test_contact_channel_requires_owner_and_source(session: Session) -> None:
    session.add(
        m.ContactChannel(
            channel_type=ChannelType.APPLICATION_URL,
            value="https://jobs.example.com/apply/1",
            value_normalized="https://jobs.example.com/apply/1",
            source_url="https://jobs.example.com/careers",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()

    org = m.Organization(name="Example Corp", normalized_name="example corp", is_demo=True)
    session.add(
        m.ContactChannel(
            organization=org,
            channel_type=ChannelType.PUBLISHED_ORGANIZATIONAL_EMAIL,
            value="jobs@example.com",
            value_normalized="jobs@example.com",
            source_url="",
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_evidence_requires_a_subject(session: Session) -> None:
    session.add(
        m.Evidence(
            source_url="https://example.com/careers",
            source_type=SourceType.OFFICIAL_WEBSITE,
            retrieved_at=NOW,
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_full_fictional_graph_and_cascade_delete(session: Session, campaign: m.Campaign) -> None:
    org = m.Organization(
        name="Example Robotics",
        normalized_name="example robotics",
        domain="example.com",
        country="GB",
        is_demo=True,
    )
    contact = m.Contact(
        organization=org,
        full_name="Sam Sample",
        normalized_name="sam sample",
        role_title="CTO",
        is_decision_maker=True,
        is_demo=True,
    )
    channel = m.ContactChannel(
        contact=contact,
        channel_type=ChannelType.PUBLISHED_PROFESSIONAL_EMAIL,
        value="sam@example.com",
        value_normalized="sam@example.com",
        source_url="https://example.com/team",
        verified_at=NOW,
        is_demo=True,
    )
    opportunity = m.Opportunity(
        organization=org,
        kind=ProspectKind.JOB,
        title="Backend Engineer",
        url="https://example.com/jobs/1",
        url_normalized="https://example.com/jobs/1",
        source_name="demo",
        fingerprint="0" * 64,
        is_demo=True,
    )
    prospect = m.Prospect(
        campaign=campaign,
        kind=ProspectKind.JOB,
        opportunity=opportunity,
        organization=org,
        contact=contact,
        dedupe_key="demo-1",
        score_total=80,
        is_demo=True,
    )
    session.add_all([channel, prospect])
    session.flush()
    session.add_all(
        [
            m.Evidence(
                source_url="https://example.com/jobs/1",
                source_type=SourceType.OFFICIAL_WEBSITE,
                retrieved_at=NOW,
                opportunity_id=opportunity.id,
                is_demo=True,
            ),
            m.Draft(prospect=prospect, subject="Hello", body="Fictional draft", is_demo=True),
            m.Activity(prospect_id=prospect.id, kind="created"),
            m.SuppressionEntry(kind=SuppressionKind.DOMAIN, value_normalized="blocked.example"),
            m.ProviderUsage(
                provider="hunter", period=QuotaPeriod.MONTH, period_start=date(2026, 1, 1)
            ),
            m.ResearchRun(campaign_id=campaign.id, mode="manual", agent="job_hunter"),
        ]
    )
    session.commit()

    session.delete(campaign.profile)
    session.commit()
    assert session.scalar(sa.select(sa.func.count()).select_from(m.Prospect)) == 0
    assert session.scalar(sa.select(sa.func.count()).select_from(m.Draft)) == 0
    # Organizations and evidence about them are independent of a campaign.
    assert session.scalar(sa.select(sa.func.count()).select_from(m.Organization)) == 1
    assert session.scalar(sa.select(sa.func.count()).select_from(m.Evidence)) == 1


def test_enum_checks_accept_new_values(session: Session) -> None:
    session.add(m.ResearchRun(mode=ResearchMode.MANUAL, agent=ResearchAgent.RESUME_WRITER))
    session.add(m.ResearchRun(mode=ResearchMode.MANUAL, agent=ResearchAgent.RESUME_REVIEWER))
    session.add(m.Activity(kind=ActivityKind.RESUME_PREPARED))
    session.commit()


def test_fact_entry_key_is_unique_per_profile(session: Session) -> None:
    profile = m.UserProfile(display_name="Alex Example", is_demo=True)
    other = m.UserProfile(display_name="Sam Sample", is_demo=True)
    session.add_all([profile, other])
    session.commit()

    def entry(owner: m.UserProfile) -> m.FactEntry:
        return m.FactEntry(
            profile_id=owner.id,
            kind=FactKind.PROJECT,
            title="Example Tool",
            source=FactSource.MANUAL,
            key="project|example tool|",
        )

    session.add_all([entry(profile), entry(other)])
    session.commit()
    session.add(entry(profile))
    with pytest.raises(IntegrityError):
        session.commit()
