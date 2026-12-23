"""Compile the filled LaTeX résumé with the user's local TeX engine.

The engine runs without shell escape, without standard input, with restricted file access and a
time limit, inside a throw-away folder under the cache directory. The command is always a list;
no shell is involved.
"""

from __future__ import annotations

import io
import os
import shutil
import subprocess
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from prospectai.logging_setup import redact
from prospectai.paths import AppPaths
from prospectai.services.preferences import ResumePreferences
from prospectai.services.resume.template import META_FILE, template_info

TEX_NAME = "resume.tex"
PDF_NAME = "resume.pdf"
LOG_NAME = "resume.log"
BUILD_LOG_NAME = "build.log"
COMPILE_TIMEOUT_SECONDS = 60
MAX_ENGINE_RUNS = 2
LOG_EXCERPT_LINES = 40
NO_ENGINE_MESSAGE = "No TeX engine found. Download the .tex files and compile them yourself."
SOURCE_EXTENSIONS = (".cls", ".sty", ".png", ".jpg", ".jpeg")

Runner = Callable[..., Any]


@dataclass
class BuildResult:
    ok: bool
    tex: str
    pdf: bytes | None
    pages: int | None
    message: str
    log_excerpt: str


def find_engine(prefs: ResumePreferences) -> Path | None:
    if prefs.engine_path:
        candidate = Path(prefs.engine_path)
        if candidate.is_file() and candidate.stem.lower() == prefs.engine:
            return candidate
    found = shutil.which(prefs.engine)
    return Path(found) if found else None


def engine_command(engine: Path, tex_name: str, *, miktex: bool) -> list[str]:
    if miktex:
        return [
            str(engine),
            "--disable-write18",
            "--disable-installer",
            "-interaction=nonstopmode",
            "-halt-on-error",
            tex_name,
        ]
    return [
        str(engine),
        "-no-shell-escape",
        "-interaction=nonstopmode",
        "-halt-on-error",
        "-file-line-error",
        tex_name,
    ]


def is_miktex(engine: Path, runner: Runner = subprocess.run) -> bool:
    try:
        done = runner(
            [str(engine), "--version"],
            timeout=10,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            errors="replace",
        )
    except Exception:
        return False
    return "MiKTeX" in f"{getattr(done, 'stdout', '')}{getattr(done, 'stderr', '')}"


def count_pages(pdf: bytes) -> int:
    return len(PdfReader(io.BytesIO(pdf)).pages)


def _log_excerpt(folder: Path) -> str:
    try:
        text = (folder / LOG_NAME).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    return redact("\n".join(text.splitlines()[-LOG_EXCERPT_LINES:]))


def _read_log(folder: Path) -> str:
    try:
        return (folder / LOG_NAME).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _fail(tex: str, message: str, folder: Path | None = None) -> BuildResult:
    excerpt = _log_excerpt(folder) if folder is not None else ""
    return BuildResult(False, tex, None, None, message, excerpt)


def compile_tex(
    paths: AppPaths, tex: str, prefs: ResumePreferences, *, runner: Runner = subprocess.run
) -> BuildResult:
    engine = find_engine(prefs)
    if engine is None:
        return _fail(tex, NO_ENGINE_MESSAGE)
    paths.cache_dir.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="resume-build-", dir=paths.cache_dir))
    try:
        template_dir = paths.resume_template_dir
        if template_dir.is_dir():
            for item in template_dir.iterdir():
                if item.is_file() and item.name != META_FILE:
                    shutil.copy2(item, folder / item.name)
        (folder / TEX_NAME).write_bytes(tex.encode("utf-8"))
        miktex = is_miktex(engine, runner)
        command = engine_command(engine, TEX_NAME, miktex=miktex)
        env = {**os.environ, "openin_any": "p", "openout_any": "p", "shell_escape": "f"}
        exit_code = 0
        for _ in range(MAX_ENGINE_RUNS):
            try:
                done = runner(
                    command,
                    cwd=folder,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=COMPILE_TIMEOUT_SECONDS,
                )
            except subprocess.TimeoutExpired:
                return _fail(
                    tex,
                    f"The TeX engine took longer than {COMPILE_TIMEOUT_SECONDS} seconds "
                    "and was stopped.",
                    folder,
                )
            except OSError:
                return _fail(tex, NO_ENGINE_MESSAGE)
            except Exception:
                return _fail(tex, "The TeX engine stopped with an error. See the log.", folder)
            exit_code = done.returncode
            if exit_code != 0 or "Rerun to get" not in _read_log(folder):
                break
        pdf_path = folder / PDF_NAME
        if exit_code != 0 or not pdf_path.is_file():
            return _fail(tex, "The TeX engine stopped with an error. See the log.", folder)
        pdf = pdf_path.read_bytes()
        try:
            pages = count_pages(pdf)
        except Exception:
            return _fail(tex, "The PDF could not be read.", folder)
        return BuildResult(
            True, tex, pdf, pages, f"Built resume.pdf ({pages} pages).", _log_excerpt(folder)
        )
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def _replace_file(path: Path, data: bytes) -> None:
    """All or nothing: the old file stays until the new one is complete."""
    temporary = path.with_name(f"{path.name}.tmp")
    try:
        temporary.write_bytes(data)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def write_output(paths: AppPaths, resume_id: int, result: BuildResult) -> Path:
    folder = paths.resume_output_dir / str(resume_id)
    folder.mkdir(parents=True, exist_ok=True)
    # The PDF first: when another program holds it open, nothing has been changed yet.
    pdf_path = folder / PDF_NAME
    if result.pdf is not None:
        _replace_file(pdf_path, result.pdf)
    else:
        pdf_path.unlink(missing_ok=True)
    _replace_file(folder / TEX_NAME, result.tex.encode("utf-8"))
    log = redact(f"{result.message}\n\n{result.log_excerpt}".rstrip() + "\n")
    _replace_file(folder / BUILD_LOG_NAME, log.encode("utf-8"))
    return folder


def zip_sources(paths: AppPaths, resume_id: int) -> bytes:
    tex_path = paths.resume_output_dir / str(resume_id) / TEX_NAME
    if not tex_path.is_file():
        raise FileNotFoundError(f"No {TEX_NAME} was written for résumé {resume_id}.")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(tex_path, TEX_NAME)
        info = template_info(paths)
        if info is not None:
            for name in info.files:
                if name != TEX_NAME and name.lower().endswith(SOURCE_EXTENSIONS):
                    archive.write(paths.resume_template_dir / name, name)
    return buffer.getvalue()
