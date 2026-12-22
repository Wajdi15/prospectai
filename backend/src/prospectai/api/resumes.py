"""Résumé template upload and check, and the résumé build settings."""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from prospectai.api.deps import PathsDep
from prospectai.db.enums import ResumeLanguage
from prospectai.services import preferences as prefs_service
from prospectai.services.resume import template as tpl
from prospectai.services.resume.build import find_engine

router = APIRouter(prefix="/api/resume", tags=["resume"])
CHUNK_SIZE = 64 * 1024
SectionTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class TemplateInfoOut(BaseModel):
    files: list[str]
    main: str
    uploaded_at: datetime


class TemplateProblemOut(BaseModel):
    line: int | None
    message: str


class TemplateCheckOut(BaseModel):
    ok: bool
    blocks: list[str]
    problems: list[TemplateProblemOut]


class TemplateUploadOut(BaseModel):
    template: TemplateInfoOut
    check: TemplateCheckOut


class SnippetOut(BaseModel):
    snippet: str


class ResumeSettingsOut(BaseModel):
    engine: Literal["pdflatex", "xelatex", "lualatex"]
    engine_path: str | None
    engine_found: bool
    page_limit: int
    section_titles: dict[str, dict[str, str]]


class ResumeSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    engine: Literal["pdflatex", "xelatex", "lualatex"]
    engine_path: str | None = None
    page_limit: int = Field(ge=1, le=3)
    section_titles: dict[str, dict[str, SectionTitle]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _check(self) -> ResumeSettingsIn:
        languages = {language.value for language in ResumeLanguage}
        for language, titles in self.section_titles.items():
            if language not in languages:
                raise ValueError(f"Unknown language: {language}")
            for block in titles:
                if block not in tpl.TEMPLATE_BLOCKS:
                    raise ValueError(f"Unknown block: {block}")
        path = (self.engine_path or "").strip()
        self.engine_path = path or None
        if path:
            candidate = Path(path)
            if not candidate.is_absolute() or not candidate.is_file():
                raise ValueError("The engine path must be an absolute path to an existing file.")
            if candidate.stem.lower() != self.engine:
                raise ValueError(f"The file name must be {self.engine} (the chosen engine).")
        return self


def _info_out(info: tpl.TemplateInfo) -> TemplateInfoOut:
    return TemplateInfoOut(files=info.files, main=info.main, uploaded_at=info.uploaded_at)


def _check_out(check: tpl.TemplateCheck) -> TemplateCheckOut:
    return TemplateCheckOut(
        ok=check.ok,
        blocks=check.blocks,
        problems=[TemplateProblemOut(line=p.line, message=p.message) for p in check.problems],
    )


def _file_limit(name: str) -> int:
    if Path(name).suffix.lower() in tpl.IMAGE_EXTENSIONS:
        return tpl.MAX_IMAGE_BYTES
    return tpl.MAX_TEXT_BYTES


@router.put("/template", response_model=TemplateUploadOut)
def upload_template(files: list[UploadFile], paths: PathsDep) -> TemplateUploadOut:
    # A plain `def` endpoint runs in a worker thread. Read in chunks and stop at the first limit.
    if len(files) > tpl.MAX_FILES:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, f"At most {tpl.MAX_FILES} files are allowed."
        )
    collected: list[tuple[str, bytes]] = []
    total = 0
    for upload in files:
        name = upload.filename or ""
        limit = _file_limit(name)
        data = bytearray()
        while chunk := upload.file.read(CHUNK_SIZE):
            data.extend(chunk)
            total += len(chunk)
            if len(data) > limit:
                raise HTTPException(
                    status.HTTP_413_CONTENT_TOO_LARGE,
                    f"{name} is larger than {limit // 1024} KB.",
                )
            if total > tpl.MAX_TOTAL_BYTES:
                raise HTTPException(
                    status.HTTP_413_CONTENT_TOO_LARGE, "The files together may be at most 5 MB."
                )
        collected.append((name, bytes(data)))
    try:
        info = tpl.store_template(paths, collected)
    except tpl.TemplateError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    return TemplateUploadOut(template=_info_out(info), check=_check_out(tpl.check_template(paths)))


@router.get("/template", response_model=TemplateInfoOut | None)
def get_template(paths: PathsDep) -> TemplateInfoOut | None:
    info = tpl.template_info(paths)
    return _info_out(info) if info else None


@router.delete("/template", status_code=status.HTTP_204_NO_CONTENT)
def delete_template(paths: PathsDep) -> None:
    tpl.delete_template(paths)


@router.get("/template/check", response_model=TemplateCheckOut)
def check_template(paths: PathsDep) -> TemplateCheckOut:
    return _check_out(tpl.check_template(paths))


@router.get("/template/snippet", response_model=SnippetOut)
def snippet() -> SnippetOut:
    return SnippetOut(snippet=tpl.STARTER_SNIPPET)


def _settings_out(paths: PathsDep) -> ResumeSettingsOut:
    resume = prefs_service.load_preferences(paths).resume
    return ResumeSettingsOut(
        engine=resume.engine,
        engine_path=resume.engine_path,
        engine_found=find_engine(resume) is not None,
        page_limit=resume.page_limit,
        section_titles={
            language.value: dict(titles) for language, titles in resume.section_titles.items()
        },
    )


@router.get("/settings", response_model=ResumeSettingsOut)
def get_settings(paths: PathsDep) -> ResumeSettingsOut:
    return _settings_out(paths)


@router.put("/settings", response_model=ResumeSettingsOut)
def put_settings(data: ResumeSettingsIn, paths: PathsDep) -> ResumeSettingsOut:
    preferences = prefs_service.load_preferences(paths)
    titles = {
        language: dict(values) for language, values in preferences.resume.section_titles.items()
    }
    for language, values in data.section_titles.items():
        titles[ResumeLanguage(language)].update(values)
    preferences.resume = prefs_service.ResumePreferences(
        engine=data.engine,
        engine_path=data.engine_path,
        page_limit=data.page_limit,
        section_titles=titles,
    )
    prefs_service.save_preferences(paths, preferences)
    return _settings_out(paths)
