"""Local profile management and onboarding.

Single-user application: there is at most one active profile (the first row).
"""

from __future__ import annotations

import shutil
from typing import Any

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.base import utcnow
from prospectai.db.enums import WorkAuthorization
from prospectai.db.models import (
    FactEntry,
    FactStatement,
    PostingSnapshot,
    ResearchRun,
    Resume,
    UserProfile,
)
from prospectai.db.session import compact_database
from prospectai.paths import AppPaths
from prospectai.schemas.profile import CvInfo, DailyTargets, ProfileOut, ProfileUpdate
from prospectai.services import eligibility, scoring
from prospectai.services.cv_service import StoredCv, delete_cv_file
from prospectai.services.exchange_files import delete_run_files
from prospectai.services.preferences import OutreachPreferences

DEFAULT_DAILY_TARGETS = DailyTargets().model_dump()


# Profile fields that scores depend on. Changing one scores every prospect again.
SCORED_FIELDS = {
    "skills",
    "target_roles",
    "target_industries",
    "services_offered",
    "target_countries",
    "work_authorization",
}


# Profile fields the contact eligibility check reads (services/eligibility.py).
ELIGIBILITY_FIELDS = {"current_country", "display_name", "postal_address"}


class OnboardingIncompleteError(ValueError):
    def __init__(self, missing: list[str]) -> None:
        super().__init__("Onboarding is incomplete: " + ", ".join(missing))
        self.missing = missing


class ProfileService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get(self) -> UserProfile | None:
        return self.session.scalars(
            sa.select(UserProfile).order_by(UserProfile.id).limit(1)
        ).first()

    def get_or_create(self) -> UserProfile:
        profile = self.get()
        if profile is None:
            profile = UserProfile(daily_targets=dict(DEFAULT_DAILY_TARGETS))
            self.session.add(profile)
            self.session.flush()
        return profile

    def update(
        self, data: ProfileUpdate, outreach: OutreachPreferences | None = None
    ) -> UserProfile:
        profile = self.get_or_create()
        changes: dict[str, Any] = data.model_dump(exclude_unset=True, mode="json")
        for field, value in changes.items():
            if field == "work_authorization" and value is not None:
                # Store only what the user explicitly chose.
                value = {k: v for k, v in value.items() if v != WorkAuthorization.UNKNOWN}
            if value is None and field in _LIST_OR_DICT_FIELDS:
                value = _LIST_OR_DICT_FIELDS[field]()
            if field in ("signature", "postal_address") and value == "":
                value = None
            setattr(profile, field, value)
        if SCORED_FIELDS & changes.keys():
            scoring.rescore(self.session)
        if ELIGIBILITY_FIELDS & changes.keys():
            self.session.flush()
            eligibility.recheck(self.session, profile, outreach or OutreachPreferences())
        self.session.commit()
        return profile

    def attach_cv(self, stored: StoredCv, paths: AppPaths) -> UserProfile:
        profile = self.get_or_create()
        previous = profile.cv_storage_name
        profile.cv_storage_name = stored.storage_name
        profile.cv_original_name = stored.original_name
        profile.cv_sha256 = stored.sha256
        profile.cv_size_bytes = stored.size_bytes
        profile.cv_text = stored.text
        profile.cv_uploaded_at = utcnow()
        self.session.commit()
        if previous and previous != stored.storage_name:
            delete_cv_file(paths, previous)
        return profile

    def remove_cv(self, paths: AppPaths) -> None:
        profile = self.get()
        if profile is None or not profile.cv_storage_name:
            return
        storage_name = profile.cv_storage_name
        profile.cv_storage_name = profile.cv_original_name = profile.cv_sha256 = None
        profile.cv_size_bytes = None
        profile.cv_text = None
        profile.cv_uploaded_at = None
        self.session.commit()
        delete_cv_file(paths, storage_name)

    def complete_onboarding(self) -> UserProfile:
        profile = self.get()
        if profile is None:
            raise OnboardingIncompleteError(["current_country", "target_countries"])
        missing = []
        if not profile.current_country:
            missing.append("current_country")
        if not profile.target_countries:
            missing.append("target_countries")
        if missing:
            raise OnboardingIncompleteError(missing)
        if profile.onboarding_completed_at is None:
            profile.onboarding_completed_at = utcnow()
            self.session.commit()
        return profile

    def delete(self, paths: AppPaths) -> bool:
        profile = self.get()
        if profile is None:
            return False
        storage_name = profile.cv_storage_name
        # Research runs keep a copy of the profile context in their task payload, and the
        # exchange folder holds their task and result files: they go with the profile.
        task_ids = self.session.scalars(sa.select(ResearchRun.task_uuid)).all()
        # Résumés, the posting texts they were written from, and the fact bank hold personal
        # data too. Statements are deleted explicitly: the entry cascade is database-side only.
        self.session.execute(sa.delete(Resume))
        self.session.execute(sa.delete(PostingSnapshot))
        self.session.execute(sa.delete(FactStatement))
        self.session.execute(sa.delete(FactEntry))
        self.session.execute(sa.delete(ResearchRun))
        self.session.delete(profile)
        self.session.commit()
        delete_cv_file(paths, storage_name)
        delete_run_files(paths, filter(None, task_ids))
        if paths.resume_dir.exists():
            shutil.rmtree(paths.resume_dir, ignore_errors=True)
        compact_database(self.session.get_bind())
        return True


_LIST_OR_DICT_FIELDS = {
    "target_countries": list,
    "target_roles": list,
    "target_industries": list,
    "services_offered": list,
    "skills": list,
    "qualifications": list,
    "work_authorization": dict,
    "daily_targets": lambda: dict(DEFAULT_DAILY_TARGETS),
}


def to_profile_out(profile: UserProfile) -> ProfileOut:
    # Every target country appears, defaulting to "unknown": never assumed.
    authorization = {
        country: profile.work_authorization.get(country, WorkAuthorization.UNKNOWN)
        for country in profile.target_countries
    }
    cv = None
    if profile.cv_storage_name and profile.cv_uploaded_at:
        cv = CvInfo(
            original_name=profile.cv_original_name or "cv",
            size_bytes=profile.cv_size_bytes or 0,
            sha256=profile.cv_sha256 or "",
            uploaded_at=profile.cv_uploaded_at,
            text_characters=len(profile.cv_text or ""),
        )
    return ProfileOut(
        id=profile.id,
        display_name=profile.display_name,
        headline=profile.headline,
        summary=profile.summary,
        current_country=profile.current_country,
        target_countries=profile.target_countries,
        work_authorization=authorization,
        target_roles=profile.target_roles,
        target_industries=profile.target_industries,
        services_offered=profile.services_offered,
        skills=profile.skills,
        qualifications=profile.qualifications,
        daily_targets=DailyTargets(**{**DEFAULT_DAILY_TARGETS, **profile.daily_targets}),
        claude_mode=profile.claude_mode,
        signature=profile.signature,
        postal_address=profile.postal_address,
        cv=cv,
        onboarding_completed=profile.onboarding_completed_at is not None,
        onboarding_completed_at=profile.onboarding_completed_at,
        is_demo=profile.is_demo,
        created_at=profile.created_at,
        updated_at=profile.updated_at,
    )
