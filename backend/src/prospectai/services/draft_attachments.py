"""The résumé attached to the email file of a message to a startup or a professor.

The draft stores only the résumé's id. The PDF is read when the draft is exported. A résumé that is
being changed, that says something the facts do not say any more, that cites a fact whose text has
changed since, or that was built again after the email was approved stops the export: it is neither
sent nor left out silently.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

import sqlalchemy as sa
from sqlalchemy.orm import Session

from prospectai.db.enums import DIRECT_KINDS, DraftStatus, ResumeStatus
from prospectai.db.models import Draft, Prospect, Resume
from prospectai.paths import AppPaths
from prospectai.services.normalize import is_valid_email
from prospectai.services.profile_service import ProfileService
from prospectai.services.resume.build import PDF_NAME, count_pages
from prospectai.services.resume.resumes import REWORDED_MESSAGE, outdated_facts

MAX_ATTACHMENT_BYTES = 5 * 1024 * 1024
ATTACHMENT_LINES = {
    "en": "Attachment: résumé (PDF)",
    "fr": "Pièce jointe : CV (PDF)",
    "de": "Anlage: Lebenslauf (PDF)",
}
# Letters that Unicode does not split into an ASCII letter and an accent.
_SPELLED_OUT = str.maketrans(
    {
        "ß": "ss", "ẞ": "SS", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE", "ø": "o", "Ø": "O",
        "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th",
        "\u0131": "i",  # dotless i
    }
)  # fmt: skip
_MAX_NAME = 80
# Problems named in one message. The page of the résumé shows all of them.
_MAX_PROBLEMS = 3


class AttachmentError(ValueError):
    pass


@dataclass
class Attachment:
    filename: str
    content: bytes


def attachment_line(language: str) -> str:
    return ATTACHMENT_LINES.get(language, ATTACHMENT_LINES["en"])


def can_attach(prospect: Prospect, recipient: str) -> bool:
    """Only an email to a startup or professor: application pages carry no file."""
    return prospect.kind in DIRECT_KINDS and is_valid_email(recipient)


def resume_choices(session: Session, paths: AppPaths, prospect_id: int) -> list[Resume]:
    """The résumés with a built PDF that still fit the facts, newest first.

    Without a TeX engine there are none.
    """
    built = session.scalars(
        sa.select(Resume)
        .where(
            Resume.prospect_id == prospect_id,
            Resume.status == ResumeStatus.PREPARED,
            Resume.pdf_pages.is_not(None),
        )
        .order_by(Resume.version.desc())
    ).all()
    outdated = outdated_facts(session, paths, built)
    return [resume for resume in built if resume.id not in outdated]


def resume_filename(display_name: str | None) -> str:
    """ASCII only, so that every mail program shows the name as it is."""
    text = unicodedata.normalize("NFKD", (display_name or "").translate(_SPELLED_OUT))
    # Accents and letters of other scripts are dropped; everything else separates the parts.
    kept = "".join(c for c in text if c.isascii() or unicodedata.category(c)[0] not in "LM")
    slug = "-".join(re.findall(r"[A-Za-z0-9]+", kept))[:_MAX_NAME].rstrip("-")
    return f"resume-{slug}.pdf" if slug else "resume.pdf"


def _outdated_text(number: int, problems: list[str]) -> str:
    if problems == [REWORDED_MESSAGE]:
        return REWORDED_MESSAGE
    more = len(problems) - _MAX_PROBLEMS
    shown = [*problems[:_MAX_PROBLEMS], *([f"And {more} more."] if more > 0 else [])]
    return (
        f"Résumé version {number} no longer fits your facts. {' '.join(shown)} "
        "Correct it and build it again, or choose another or none."
    )


def load_attachment(session: Session, paths: AppPaths, draft: Draft) -> Attachment | None:
    """The chosen résumé's PDF as it is now. Raises AttachmentError when it cannot be sent."""
    if draft.resume_id is None:
        return None
    resume = session.get(Resume, draft.resume_id)
    if resume is None or resume.prospect_id != draft.prospect_id:
        raise AttachmentError("The attached résumé is gone. Choose another or none.")
    number = resume.version
    if resume.status != ResumeStatus.PREPARED:
        raise AttachmentError(
            f"Résumé version {number} changed after it was attached. "
            "Build it again, or choose another or none."
        )
    if problems := outdated_facts(session, paths, [resume]).get(resume.id):
        raise AttachmentError(_outdated_text(number, problems))
    # Built from the integer id only, never from stored text.
    path = paths.resume_output_dir / str(int(resume.id)) / PDF_NAME
    try:
        with path.open("rb") as file:
            content = file.read(MAX_ATTACHMENT_BYTES + 1)
    except OSError as exc:
        raise AttachmentError(
            f"The PDF of résumé version {number} is missing. "
            "Build it again, or choose another or none."
        ) from exc
    if len(content) > MAX_ATTACHMENT_BYTES:
        raise AttachmentError(f"The PDF of résumé version {number} is larger than 5 MB.")
    # A rebuild that failed late can leave another file behind while the row says "prepared".
    try:
        pages = count_pages(content)
    except Exception:  # pypdf raises many kinds of errors for a damaged file
        pages = None
    if pages is None or pages != resume.pdf_pages:
        raise AttachmentError(
            f"The PDF of résumé version {number} is damaged or out of date. "
            "Build it again, or choose another or none."
        )
    # Last, because a new review does not help against any of the others.
    if draft.approved_at and resume.prepared_at and resume.prepared_at > draft.approved_at:
        raise AttachmentError(
            f"Résumé version {number} was built again after you approved this email. "
            "Review the email again."
        )
    profile = ProfileService(session).get()
    return Attachment(resume_filename(profile.display_name if profile else None), content)


def attachment_problem(session: Session, paths: AppPaths, draft: Draft) -> str | None:
    """Why the chosen résumé cannot go out with this draft, for the draft page."""
    if draft.status == DraftStatus.DISCARDED or draft.sent_at is not None:
        return None
    try:
        load_attachment(session, paths, draft)
    except AttachmentError as exc:
        return str(exc)
    return None
