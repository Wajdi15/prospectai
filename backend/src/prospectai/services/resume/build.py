"""Compile the filled LaTeX résumé with the user's local TeX engine.

The engine runs without shell escape, without standard input, with restricted file access and a
time limit, inside a throw-away folder under the cache directory. The command is always a list;
no shell is involved.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import zipfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pypdf import PdfReader

from prospectai.logging_setup import redact
from prospectai.paths import AppPaths
from prospectai.services.normalize import sha256_text
from prospectai.services.preferences import ResumePreferences
from prospectai.services.resume.template import META_FILE, template_info

TEX_NAME = "resume.tex"
PDF_NAME = "resume.pdf"
LOG_NAME = "resume.log"
BUILD_LOG_NAME = "build.log"
# The files of the last build while new ones take their place. It exists only that long.
KEPT_NAME = "previous.zip"
# The texts of the cited facts at the time of the build, as hashes by the id of the fact.
FACTS_NAME = "facts.json"
OUTPUT_NAMES = (PDF_NAME, TEX_NAME, BUILD_LOG_NAME, FACTS_NAME)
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


def _temporary(path: Path) -> Path:
    return path.with_name(f"{path.name}.tmp")


def _keep_aside(folder: Path) -> None:
    """All old files in one file, so that it is complete or not there at any moment."""
    kept = folder / KEPT_NAME
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name in OUTPUT_NAMES:
            if (folder / name).is_file():
                archive.writestr(name, (folder / name).read_bytes())
    _temporary(kept).write_bytes(buffer.getvalue())
    os.replace(_temporary(kept), kept)


def _read(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


def _is_source(tex: bytes | None, stored_tex: str | None) -> bool:
    return tex is not None and hashlib.sha256(tex).hexdigest() == stored_tex


def _put_back(folder: Path, stored_tex: str | None = None) -> None:
    """Undo a save that did not finish, whether it failed just now or the program ended in it.

    When only deleting the kept files failed, the save did finish and its files stay: then the
    row's hash, `stored_tex`, is that of the new LaTeX source. When both sources are the same,
    the new files may be incomplete, and the old ones fit the row as well.
    """
    kept = folder / KEPT_NAME
    if kept.is_file():
        try:
            with zipfile.ZipFile(kept) as archive:
                old = {name: archive.read(name) for name in archive.namelist()}
        except zipfile.BadZipFile:  # emptied, or after a power cut: nothing can be put back
            old = {}
            keep_new = True
        else:
            keep_new = _is_source(_read(folder / TEX_NAME), stored_tex) and not _is_source(
                old.get(TEX_NAME), stored_tex
            )
        for name in () if keep_new else OUTPUT_NAMES:
            path = folder / name
            if _read(path) == old.get(name):
                continue  # also the file that could not be replaced because it is open
            if name in old:
                _temporary(path).write_bytes(old[name])
                os.replace(_temporary(path), path)
            else:
                path.unlink()
        kept.unlink()
    for name in (*OUTPUT_NAMES, KEPT_NAME):
        if _temporary(folder / name).is_file():
            _temporary(folder / name).unlink()


def write_output(
    paths: AppPaths,
    resume_id: int,
    result: BuildResult,
    store: Callable[[], None] | None = None,
    stored_tex: str | None = None,
    facts: Mapping[int, str] | None = None,
) -> Path:
    """Save all files of a build or none: after an error the last build is as it was.

    `store` saves what belongs to the files, the row in the database. When it fails, the old
    files come back too. `stored_tex` is the hash of the LaTeX source the row has until then.
    `facts` are the texts of the facts that the résumé cites, by id.
    """
    folder = paths.resume_output_dir / str(resume_id)
    folder.mkdir(parents=True, exist_ok=True)
    _put_back(folder, stored_tex)
    log = redact(f"{result.message}\n\n{result.log_excerpt}".rstrip() + "\n")
    new = {TEX_NAME: result.tex.encode("utf-8"), BUILD_LOG_NAME: log.encode("utf-8")}
    if result.pdf is not None:
        new[PDF_NAME] = result.pdf
    if facts is not None:
        hashes = {str(id_): sha256_text(text) for id_, text in facts.items()}
        new[FACTS_NAME] = json.dumps(hashes).encode("utf-8")
    try:
        for name, data in new.items():
            _temporary(folder / name).write_bytes(data)
        _keep_aside(folder)
        for name in new:
            os.replace(_temporary(folder / name), folder / name)
        for name in (PDF_NAME, FACTS_NAME):
            if name not in new and (folder / name).is_file():
                (folder / name).unlink()
        if store is not None:
            store()
    except BaseException:
        # What cannot be put back now is put back by the next build.
        with contextlib.suppress(OSError):
            _put_back(folder)
        raise
    # The new build counts from here on, so a problem with the kept files is no failure.
    try:
        (folder / KEPT_NAME).unlink()
    except OSError:
        # Emptied, they cannot take the place of this build when the next one fails.
        with contextlib.suppress(OSError):
            (folder / KEPT_NAME).write_bytes(b"")
    return folder


def built_from(paths: AppPaths, resume_id: int) -> dict[str, str]:
    """What `write_output` stored about the facts. Empty for a build of an older version."""
    try:
        path = paths.resume_output_dir / str(int(resume_id)) / FACTS_NAME
        found = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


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
