"""Suggest project facts from a user's public GitHub repositories (no token)."""

from __future__ import annotations

import contextlib
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime

from prospectai.db.enums import FactKind, FactSource
from prospectai.services.cv_extraction import find_skills
from prospectai.services.http_client import HttpError, ResponseTooLargeError, SafeHttpClient
from prospectai.services.resume.contact import is_contact_line
from prospectai.services.resume.facts import SuggestedEntry, SuggestedStatement

GITHUB_API = "https://api.github.com"
USERNAME = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
MAX_PAGES = 3
PER_PAGE = 100
README_MAX_BYTES = 64 * 1024
PARAGRAPH_MAX = 500


class GithubError(ValueError):
    pass


class GithubLimitError(GithubError):
    def __init__(
        self,
        message: str,
        reset_at: datetime | None = None,
        entries: list[SuggestedEntry] | None = None,
    ) -> None:
        super().__init__(message)
        self.reset_at = reset_at
        self.entries: list[SuggestedEntry] = entries if entries is not None else []


@dataclass
class RepoInfo:
    name: str
    description: str | None
    url: str
    language: str | None
    topics: list[str]
    fork: bool
    archived: bool
    created_at: datetime
    pushed_at: datetime


@dataclass
class Allowance:
    remaining: int | None = None
    reset_at: datetime | None = None


@dataclass
class _Session:
    http: SafeHttpClient
    allowance: Allowance = field(default_factory=Allowance)

    def get(self, url: str, *, accept: str, params=None, max_bytes: int | None = None):
        if self.allowance.remaining == 0:
            raise _limit_error(self.allowance)
        kwargs = {"max_bytes": max_bytes} if max_bytes else {}
        try:
            result = self.http.get(
                url,
                params=params,
                headers={"Accept": accept},
                allow_http=False,
                follow_redirects=False,
                **kwargs,
            )
        except ResponseTooLargeError:
            raise
        except HttpError as exc:
            raise GithubError(f"GitHub could not be reached: {exc}") from exc
        self._read_allowance(result.headers)
        if result.status_code in (403, 429) and self.allowance.remaining == 0:
            raise _limit_error(self.allowance)
        return result

    def _read_allowance(self, headers) -> None:
        remaining = _int(headers.get("x-ratelimit-remaining"))
        reset = _int(headers.get("x-ratelimit-reset"))
        if remaining is not None:
            self.allowance.remaining = remaining
        if reset is not None:
            with contextlib.suppress(OverflowError, OSError, ValueError):
                self.allowance.reset_at = datetime.fromtimestamp(reset, UTC)


def _int(value: str | None) -> int | None:
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def _limit_error(allowance: Allowance) -> GithubLimitError:
    when = (
        f" Try again after {allowance.reset_at:%Y-%m-%d %H:%M} UTC." if allowance.reset_at else ""
    )
    return GithubLimitError(
        f"The GitHub request allowance is used up.{when}", reset_at=allowance.reset_at
    )


def _check_username(username: str) -> None:
    if not USERNAME.fullmatch(username or ""):
        raise GithubError("Not a valid GitHub username")


def _parse_time(value: object) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise GithubError("GitHub returned an unexpected answer") from exc
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _repo_from_json(item: object) -> RepoInfo:
    if not isinstance(item, dict):
        raise GithubError("GitHub returned an unexpected answer")
    try:
        topics = item.get("topics") or []
        return RepoInfo(
            name=str(item["name"]),
            description=item.get("description") or None,
            url=str(item["html_url"]),
            language=item.get("language") or None,
            topics=[str(t) for t in topics] if isinstance(topics, list) else [],
            fork=bool(item.get("fork")),
            archived=bool(item.get("archived")),
            created_at=_parse_time(item["created_at"]),
            pushed_at=_parse_time(item["pushed_at"]),
        )
    except KeyError as exc:
        raise GithubError("GitHub returned an unexpected answer") from exc


def _list(session: _Session, username: str) -> list[RepoInfo]:
    repos: list[RepoInfo] = []
    for page in range(1, MAX_PAGES + 1):
        try:
            result = session.get(
                f"{GITHUB_API}/users/{username}/repos",
                accept="application/vnd.github+json",
                params={"type": "owner", "sort": "pushed", "per_page": PER_PAGE, "page": page},
            )
        except ResponseTooLargeError as exc:
            raise GithubError("GitHub returned too much data") from exc
        if result.status_code == 404:
            raise GithubError("GitHub user not found")
        if not result.ok:
            raise GithubError(f"GitHub answered with status {result.status_code}")
        try:
            data = _json_list(result.text())
        except ValueError as exc:
            raise GithubError("GitHub returned an unexpected answer") from exc
        repos.extend(_repo_from_json(item) for item in data)
        if len(data) < PER_PAGE:
            break
    return repos


def _json_list(text: str) -> list:
    data = json.loads(text)
    if not isinstance(data, list):
        raise ValueError("not a list")
    return data


def list_repositories(http: SafeHttpClient, username: str) -> tuple[list[RepoInfo], Allowance]:
    _check_username(username)
    session = _Session(http)
    return _list(session, username), session.allowance


def import_repositories(
    http: SafeHttpClient, username: str, names: list[str]
) -> tuple[list[SuggestedEntry], Allowance]:
    _check_username(username)
    session = _Session(http)
    by_name = {repo.name: repo for repo in _list(session, username)}
    entries: list[SuggestedEntry] = []
    for name in names:
        repo = by_name.get(name)
        if repo is None:
            continue
        try:
            readme = _read_readme(session, username, repo.name)
        except GithubLimitError as exc:
            exc.entries = entries
            raise
        entries.append(_entry(repo, readme))
    return entries, session.allowance


def _read_readme(session: _Session, username: str, name: str) -> str | None:
    try:
        result = session.get(
            f"{GITHUB_API}/repos/{username}/{name}/readme",
            accept="application/vnd.github.raw",
            max_bytes=README_MAX_BYTES,
        )
    except ResponseTooLargeError:
        return None
    if result.status_code == 404:
        return None
    if not result.ok:
        raise GithubError(f"GitHub answered with status {result.status_code}")
    return result.text()


def _entry(repo: RepoInfo, readme: str | None) -> SuggestedEntry:
    statements: list[SuggestedStatement] = []
    description = _tidy(repo.description or "")
    if description and not is_contact_line(repo.description or ""):
        statements.append(SuggestedStatement(text=_cut(description)))
    paragraph = first_paragraph(readme or "")
    if paragraph:
        statements.append(SuggestedStatement(text=paragraph))
    return SuggestedEntry(
        kind=FactKind.PROJECT,
        title=repo.name,
        source=FactSource.GITHUB,
        source_ref=repo.url,
        dates_text=_years(repo),
        url=repo.url,
        technologies=find_skills(" ".join([repo.language or "", *repo.topics])),
        statements=statements,
    )


def _years(repo: RepoInfo) -> str:
    start, end = repo.created_at.year, repo.pushed_at.year
    return str(start) if start == end else f"{start} \u2013 {end}"


_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)|!\[[^\]]*\]\[[^\]]*\]")
_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)|\[([^\]]*)\]\[[^\]]*\]")
_TAG = re.compile(r"<[^>]*>")
_EMPHASIS = re.compile(r"(?<!\w)([*_]{1,3})(\S(?:.*?\S)?)\1(?!\w)")


def _tidy(text: str) -> str:
    text = _IMAGE.sub("", text)
    text = _LINK.sub(lambda m: m.group(1) or m.group(2) or "", text)
    text = _TAG.sub("", text)
    text = text.replace("`", "").replace("~~", "")
    text = _EMPHASIS.sub(r"\2", text)
    return " ".join(text.split())


def _cut(text: str) -> str:
    if len(text) <= PARAGRAPH_MAX:
        return text
    cut = text[:PARAGRAPH_MAX]
    if not text[PARAGRAPH_MAX].isspace() and " " in cut:
        cut = cut.rsplit(" ", 1)[0]
    return cut.rstrip()


def first_paragraph(markdown: str) -> str:
    """First real paragraph: headings, badges, images and blank lines are skipped."""
    for block in re.split(r"\n\s*\n", markdown.replace("\r\n", "\n")):
        lines = [
            ln
            for ln in block.split("\n")
            if not ln.lstrip().startswith("#") and not is_contact_line(ln)
        ]
        text = _tidy(" ".join(lines))
        if text and re.search(r"\w", text):
            return _cut(text)
    return ""
