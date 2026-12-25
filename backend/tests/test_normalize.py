"""Normalization and dedupe keys."""

from __future__ import annotations

import pytest

from prospectai.services.normalize import (
    InvalidUrlError,
    domain_of,
    fingerprint,
    is_free_mail_domain,
    is_valid_email,
    normalize_name,
    normalize_phone,
    normalize_url,
    validate_public_url,
)


def test_normalize_url_removes_tracking_and_cosmetic_differences() -> None:
    a = normalize_url("HTTP://WWW.Jobs.Example.com:80/acme/role/?utm_source=x&b=2&a=1#apply")
    b = normalize_url("https://jobs.example.com/acme/role?a=1&b=2&fbclid=abc")
    assert a == b == "https://jobs.example.com/acme/role?a=1&b=2"


def test_normalize_url_keeps_job_board_ids() -> None:
    assert "gh_jid=123" in normalize_url("https://boards.example.com/acme?gh_jid=123")


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "ftp://files.example.com/a",
        "https://user:secret@example.com/",
        "http://localhost:8765/api/profile",
        "http://127.0.0.1/",
        "http://[::1]/",
        "http://10.0.0.5/admin",
        "http://intranet/",
        "https://printer.local/",
    ],
)
def test_validate_public_url_rejects_unsafe_urls(url: str) -> None:
    with pytest.raises(InvalidUrlError):
        validate_public_url(url)


@pytest.mark.parametrize(
    "url",
    [
        # A browser reads "\\" as "/", so the first one opens evil.example.org.
        "https://evil.example.org\\.acme.example.com/apply",
        "https://acme.example.com/a\\b",
        "https://acme.example.com/apply here",
        "https://acme.example.com/a\tb",
        "https://acme.example.com/a\nb",
        "https://evil.example.org\n.acme.example.com/",
        "https://acme.example.com/a\u00a0b",
        "https://acme.example.com/a\u2028b",
        "https://acme.example.com/a\x00b",
        "https://acme.example.com/a\x7fb",
        "https://acme.example.com/a\u200bb",
        "https://acme.example.com/\u202egnp.exe",
        # Hosts that are not what they look like.
        "https://evil.example.org%2f.acme.example.com/",
        "https://%61cme.example.com/",
        "https://acme.example.com%00.evil.example.org/",
        "https://@acme.example.com/",
        "https://acme.example.com@evil.example.org/",
        "https://acme.example.com:443@evil.example.org/",
        "https://acme\u3002example.com/",
        "https://acme.example\uff0ecom/",
        "https://acme.example\uff61com/",
        "https://acme\u2024example.com/",
        "https://\uff41cme.example.com/",
        "https://acme.example.com;evil.example.org/",
        "https://acme.example.com\uff0fevil.example.org/",
        "https://acme..example.com/",
        "https://.example.com/",
        # Numbers that a browser takes for an address of the own computer.
        "http://127.1/",
        "http://0x7f.0.0.1/",
        "http://0177.0.0.01/",
        "http://127.0.0.1./",
    ],
)
def test_links_that_open_another_site_are_refused(url: str) -> None:
    with pytest.raises(InvalidUrlError):
        validate_public_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://acme.example.com/a%20b",
        "https://acme.example.com/a%5Cb?next=%0A",
        "https://acme.example.com/stra\u00dfe?q=\u00e4+b#\u00f6",
        "https://b\u00fccher.example.com/",
        "https://bu\u0308cher.example.com/",
        "https://xn--bcher-kva.example.com/",
        "https://\u4f8b\u3048.example.com/",
        "https://my_app-2.example.com:8443/@sam/post;v=1",
        "https://acme.example.com./",
        "https://acme.example.com",
    ],
)
def test_ordinary_links_are_kept(url: str) -> None:
    assert validate_public_url(f" \n{url}\t") == url


def test_domain_strips_www() -> None:
    assert domain_of("https://www.Acme.Example.com/about") == "acme.example.com"


def test_names_ignore_case_accents_punctuation_and_legal_suffixes() -> None:
    assert normalize_name("Ácme Exämple, GmbH", strip_legal_suffix=True) == "acme example"
    assert normalize_name("ACME-Example Ltd.", strip_legal_suffix=True) == "acme example"
    assert normalize_name("Sam  O'Sample") == "sam o sample"


def test_fingerprint_matches_same_opening_with_different_formatting() -> None:
    assert fingerprint("job", "Acme Example GmbH", "Senior Engineer (Python)", "de") == (
        fingerprint("job", "acme example", "senior engineer python", "DE")
    )
    assert fingerprint("job", "Acme", "Engineer", "DE") != fingerprint(
        "job", "Acme", "Engineer", "NL"
    )


def test_email_rules() -> None:
    assert is_valid_email("sam.sample@acme.example.com")
    assert not is_valid_email("sam@@example.com")
    assert not is_valid_email("sam..x@example.com")
    assert is_free_mail_domain("gmail.com")
    assert is_free_mail_domain("yahoo.co.uk")
    assert not is_free_mail_domain("acme.example.com")


def test_phone_normalization() -> None:
    assert normalize_phone("+44 20 7946 0123") == "+442079460123"
    assert normalize_phone("020 7946 0123") == "02079460123"
