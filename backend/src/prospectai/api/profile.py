"""Profile, CV upload and onboarding endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, UploadFile, status

from prospectai.api.deps import PathsDep, SessionDep, SettingsDep
from prospectai.schemas.profile import (
    CvUploadResult,
    ProfileOut,
    ProfileUpdate,
    Suggestion,
)
from prospectai.services.cv_extraction import extract_suggestions
from prospectai.services.cv_service import CvRejectedError, store_cv
from prospectai.services.preferences import load_preferences
from prospectai.services.profile_service import (
    OnboardingIncompleteError,
    ProfileService,
    to_profile_out,
)

router = APIRouter(prefix="/api/profile", tags=["profile"])
CHUNK_SIZE = 64 * 1024


@router.get("", response_model=ProfileOut)
def get_profile(session: SessionDep) -> ProfileOut:
    profile = ProfileService(session).get()
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No profile yet. Start onboarding.")
    return to_profile_out(profile)


@router.put("", response_model=ProfileOut)
def update_profile(data: ProfileUpdate, session: SessionDep, paths: PathsDep) -> ProfileOut:
    outreach = load_preferences(paths).outreach
    return to_profile_out(ProfileService(session).update(data, outreach))


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
def delete_profile(
    session: SessionDep, paths: PathsDep, confirm: Annotated[str, Query()] = ""
) -> None:
    if confirm != "DELETE":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Pass confirm=DELETE to delete the profile and its CV."
        )
    if not ProfileService(session).delete(paths):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No profile to delete.")


@router.post("/cv", response_model=CvUploadResult, status_code=status.HTTP_201_CREATED)
def upload_cv(
    file: UploadFile, session: SessionDep, paths: PathsDep, settings: SettingsDep
) -> CvUploadResult:
    # A plain `def` endpoint runs in a worker thread, so parsing a large or crafted PDF never
    # blocks other requests. Read in chunks and stop as soon as the limit is passed.
    data = bytearray()
    while chunk := file.file.read(CHUNK_SIZE):
        data.extend(chunk)
        if len(data) > settings.max_upload_bytes:
            raise HTTPException(
                status.HTTP_413_CONTENT_TOO_LARGE,
                f"The file is larger than {settings.max_upload_bytes // (1024 * 1024)} MB.",
            )
    try:
        stored = store_cv(
            bytes(data),
            file.filename,
            paths,
            max_bytes=settings.max_upload_bytes,
            max_pages=settings.max_pdf_pages,
        )
    except CvRejectedError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    profile = ProfileService(session).attach_cv(stored, paths)
    out = to_profile_out(profile)
    assert out.cv is not None  # noqa: S101 - attach_cv always sets the CV fields
    return CvUploadResult(
        cv=out.cv,
        suggestions=[Suggestion(**vars(s)) for s in extract_suggestions(stored.text)],
    )


@router.get("/cv/suggestions", response_model=list[Suggestion])
def cv_suggestions(session: SessionDep) -> list[Suggestion]:
    profile = ProfileService(session).get()
    if profile is None or not profile.cv_text:
        return []
    return [Suggestion(**vars(s)) for s in extract_suggestions(profile.cv_text)]


@router.delete("/cv", status_code=status.HTTP_204_NO_CONTENT)
def delete_cv(session: SessionDep, paths: PathsDep) -> None:
    ProfileService(session).remove_cv(paths)


@router.post("/complete-onboarding", response_model=ProfileOut)
def complete_onboarding(session: SessionDep) -> ProfileOut:
    try:
        return to_profile_out(ProfileService(session).complete_onboarding())
    except OnboardingIncompleteError as exc:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, {"missing": exc.missing}
        ) from exc
