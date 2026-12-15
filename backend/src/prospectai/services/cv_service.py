"""CV upload validation, storage and text extraction.

The client filename is only kept for display. Files are stored in the private CV folder
under a random name, so a crafted filename can never choose where the file is written.
"""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path, PurePath
from uuid import uuid4

import pymupdf

from prospectai.paths import AppPaths
from prospectai.security import display_filename, ensure_within

ALLOWED_SUFFIXES = (".pdf", ".txt")
MAX_TEXT_CHARS = 100_000
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class CvRejectedError(ValueError):
    """The uploaded file is not an acceptable CV. The message is safe to show to the user."""


@dataclass(frozen=True)
class StoredCv:
    storage_name: str
    original_name: str
    sha256: str
    size_bytes: int
    text: str


def _clean(text: str) -> str:
    text = _CONTROL.sub(" ", text.replace("\r\n", "\n").replace("\r", "\n"))
    return text.strip()[:MAX_TEXT_CHARS]


def _pdf_text(data: bytes, max_pages: int) -> str:
    if b"%PDF-" not in data[:1024]:
        raise CvRejectedError("The file is not a valid PDF.")
    try:
        document = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise CvRejectedError("The PDF could not be read.") from exc
    with document:
        if document.needs_pass or document.is_encrypted:
            raise CvRejectedError("Password-protected PDFs are not supported.")
        if document.page_count > max_pages:
            raise CvRejectedError(f"The PDF has more than {max_pages} pages.")
        text = "\n".join(page.get_text("text") for page in document)
    return _clean(text)


def _txt_text(data: bytes) -> str:
    if b"\x00" in data:
        raise CvRejectedError("The text file contains binary data.")
    try:
        return _clean(data.decode("utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise CvRejectedError("Text CVs must be UTF-8 encoded.") from exc


def store_cv(
    data: bytes, filename: str | None, paths: AppPaths, *, max_bytes: int, max_pages: int
) -> StoredCv:
    if not data:
        raise CvRejectedError("The file is empty.")
    if len(data) > max_bytes:
        raise CvRejectedError(f"The file is larger than {max_bytes // (1024 * 1024)} MB.")
    original_name = display_filename(filename)
    suffix = PurePath(original_name).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise CvRejectedError("Only PDF and plain-text (.txt) CVs are supported.")

    text = _pdf_text(data, max_pages) if suffix == ".pdf" else _txt_text(data)

    storage_name = f"{uuid4().hex}{suffix}"
    target = ensure_within(paths.cv_dir, paths.cv_dir / storage_name)
    with open(target, "xb") as handle:
        handle.write(data)
    if os.name == "posix":
        target.chmod(0o600)
    return StoredCv(
        storage_name=storage_name,
        original_name=original_name,
        sha256=hashlib.sha256(data).hexdigest(),
        size_bytes=len(data),
        text=text,
    )


def delete_cv_file(paths: AppPaths, storage_name: str | None) -> None:
    if not storage_name:
        return
    target: Path = ensure_within(paths.cv_dir, paths.cv_dir / storage_name)
    target.unlink(missing_ok=True)
