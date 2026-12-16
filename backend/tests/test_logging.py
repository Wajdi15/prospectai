from __future__ import annotations

import logging

from prospectai.logging_setup import configure_logging, redact, shutdown_logging
from prospectai.paths import AppPaths


def test_redacts_emails_phones_and_secrets() -> None:
    line = (
        "contact sam@example.com or +44 20 7946 0123, api_key=abcdef123456 "
        "Authorization: Bearer abc.def.ghi token: 'xyz987654321'"
    )
    cleaned = redact(line)
    for secret in ("sam@example.com", "7946", "abcdef123456", "abc.def.ghi", "xyz987654321"):
        assert secret not in cleaned
    assert "[email]" in cleaned
    assert "[phone]" in cleaned


def test_dates_and_counts_are_not_mangled() -> None:
    assert redact("imported 1234567 rows on 2026-01-15") == "imported 1234567 rows on 2026-01-15"


def test_log_file_is_redacted(app_paths: AppPaths) -> None:
    app_paths.ensure()
    configure_logging(app_paths)
    logging.getLogger("prospectai.test").warning("user %s failed", "sam@example.com")
    shutdown_logging()
    content = (app_paths.logs_dir / "prospectai.log").read_text(encoding="utf-8")
    assert "sam@example.com" not in content
    assert "user [email] failed" in content


def test_redaction_stays_fast_on_long_runs() -> None:
    import time

    started = time.perf_counter()
    redact("a" * 100_000 + " " + "1." * 50_000)
    assert time.perf_counter() - started < 2
    assert redact("write to alex@example.com") == "write to [email]"
