"""Logging to a rotating file in the data root, with PII and secret redaction."""

from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler

from prospectai.paths import AppPaths

# Shared with the résumé result checks, which reject text that carries either.
EMAIL_PATTERN = re.compile(
    r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}"
)
PHONE_PATTERN = re.compile(r"(?<![\w+])\+\d{1,3}[\s.-]?\(?\d{1,4}\)?(?:[\s.-]?\d{2,4}){2,4}(?!\w)")

_REDACTIONS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]+"), r"\1 [redacted]"),
    (
        re.compile(r"(?i)\b(api[_-]?key|token|secret|password)\b(\s*[:=]\s*)['\"]?[^\s'\",;]+"),
        r"\1\2[redacted]",
    ),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{10,}"), "[redacted-key]"),
    # Bounded repeats and a lookbehind keep these linear on long runs of characters.
    (EMAIL_PATTERN, "[email]"),
    (PHONE_PATTERN, "[phone]"),
]


def redact(text: str) -> str:
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFilter(logging.Filter):
    """Formats the message, then masks emails, phone numbers and credentials."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = redact(record.getMessage())
        record.args = None
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = redact(record.exc_text)
        return True


def shutdown_logging() -> None:
    """Close and remove the ProspectAI file handler (releases the file on Windows)."""
    logger = logging.getLogger("prospectai")
    for handler in list(logger.handlers):
        if getattr(handler, "_prospectai", False):
            logger.removeHandler(handler)
            handler.close()


def configure_logging(paths: AppPaths, level: int = logging.INFO) -> None:
    shutdown_logging()
    handler = RotatingFileHandler(
        paths.logs_dir / "prospectai.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(RedactingFilter())
    handler._prospectai = True  # type: ignore[attr-defined]
    logger = logging.getLogger("prospectai")
    logger.addHandler(handler)
    logger.setLevel(level)
