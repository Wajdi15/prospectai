"""CORDIS: EU-funded research projects and the organizations coordinating them.

ProspectAI reads the official monthly CSV dataset that the user downloads in a browser
(cordis.europa.eu's robots.txt does not allow automated downloads of /data/). The file is
indexed once into a local SQLite cache; searches never touch the network.

Dataset: https://data.europa.eu/data/datasets/cordis-eu-research-projects-under-horizon-europe-2021-2027
Licence: CC BY 4.0 (https://cordis.europa.eu/about/legal).
"""

from __future__ import annotations

import csv
import io
import sqlite3
import zipfile
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from prospectai.paths import AppPaths
from prospectai.services.normalize import InvalidUrlError, clean_text, validate_public_url
from prospectai.services.sources.quota import SourceError

PROJECT_URL = "https://cordis.europa.eu/project/id/{id}"
CACHE_NAME = "cordis.sqlite3"
MAX_ZIP_BYTES = 500_000_000
MAX_MEMBER_BYTES = 400_000_000
ORG_TYPES = {
    "HES": "university",
    "REC": "research_institute",
    "PRC": "company",
    "PUB": "public_body",
    "OTH": "other",
}
BASE_QUERY = (
    "SELECT p.id, p.acronym, p.title, p.objective, p.end_date, o.name, o.activity_type, "
    "o.country, o.url, o.city FROM project p JOIN org o ON o.project_id = p.id "
    "WHERE o.role = 'coordinator' AND (p.end_date IS NULL OR p.end_date >= ?)"
)
csv.field_size_limit(10_000_000)


@dataclass(frozen=True)
class CordisStatus:
    file: str | None
    indexed_at: str | None
    projects: int
    organizations: int


def dataset_files(paths: AppPaths) -> list[Path]:
    """CORDIS CSV zips placed in the imports folder, newest first."""
    files = [
        f
        for f in paths.imports_dir.glob("cordis-*projects-csv*.zip")
        if f.is_file() and not f.is_symlink()
    ]
    return sorted(files, key=lambda f: f.stat().st_mtime, reverse=True)


def _cache(paths: AppPaths) -> Path:
    return paths.cache_dir / CACHE_NAME


def _rows(archive: zipfile.ZipFile, name: str) -> Iterator[dict[str, str]]:
    member = next((i for i in archive.infolist() if i.filename.endswith(name)), None)
    if member is None:
        raise SourceError(f"The file has no {name}. Download the CSV version of the dataset.")
    if member.file_size > MAX_MEMBER_BYTES:
        raise SourceError(f"{name} in the file is unexpectedly large.")
    with archive.open(member) as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline="")
        yield from csv.DictReader(text, delimiter=";", quotechar='"')


def _date(value: str) -> str | None:
    try:
        return date.fromisoformat(value.strip()[:10]).isoformat()
    except ValueError:
        return None


def build_index(paths: AppPaths) -> CordisStatus:
    files = dataset_files(paths)
    if not files:
        raise SourceError(
            f"No CORDIS file found. Download the CSV dataset and put it in {paths.imports_dir}."
        )
    source = files[0]
    if source.stat().st_size > MAX_ZIP_BYTES:
        raise SourceError("The CORDIS file is unexpectedly large.")
    target = _cache(paths)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    try:
        archive = zipfile.ZipFile(source)
    except zipfile.BadZipFile as exc:
        raise SourceError("The CORDIS file is not a valid zip file.") from exc
    with archive, closing(sqlite3.connect(tmp)) as db, db:
        db.executescript(
            """
            CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE project (id TEXT PRIMARY KEY, acronym TEXT, title TEXT,
                objective TEXT, keywords TEXT, start_date TEXT, end_date TEXT, status TEXT,
                search TEXT);
            CREATE TABLE org (project_id TEXT, name TEXT, activity_type TEXT, country TEXT,
                url TEXT, role TEXT, city TEXT);
            CREATE INDEX org_project ON org (project_id);
            """
        )
        projects = 0
        for row in _rows(archive, "project.csv"):
            if not row.get("id") or not row.get("title"):
                continue
            title, objective = clean_text(row["title"]), clean_text(row.get("objective") or "")
            keywords = clean_text(row.get("keywords") or "")
            db.execute(
                "INSERT OR REPLACE INTO project VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    row["id"].strip(),
                    clean_text(row.get("acronym") or "")[:60],
                    title[:500],
                    objective[:4000],
                    keywords[:1000],
                    _date(row.get("startDate") or ""),
                    _date(row.get("endDate") or ""),
                    (row.get("status") or "").strip()[:20],
                    f"{title} {keywords} {objective}".casefold(),
                ),
            )
            projects += 1
        organizations = 0
        for row in _rows(archive, "organization.csv"):
            if not row.get("projectID") or not row.get("name"):
                continue
            db.execute(
                "INSERT INTO org VALUES (?,?,?,?,?,?,?)",
                (
                    row["projectID"].strip(),
                    clean_text(row["name"])[:300],
                    (row.get("activityType") or "").strip()[:5],
                    (row.get("country") or "").strip().upper()[:2],
                    (row.get("organizationURL") or "").strip()[:500],
                    (row.get("role") or "").strip().lower()[:20],
                    clean_text(row.get("city") or "")[:100],
                ),
            )
            organizations += 1
        if not projects:
            raise SourceError("No projects were found in the CORDIS file.")
        indexed_at = datetime.now(UTC).isoformat(timespec="seconds")
        db.executemany(
            "INSERT INTO meta VALUES (?, ?)",
            [("file", source.name), ("indexed_at", indexed_at)],
        )
    tmp.replace(target)
    return CordisStatus(source.name, indexed_at, projects, organizations)


def status(paths: AppPaths) -> CordisStatus:
    cache = _cache(paths)
    if not cache.is_file():
        return CordisStatus(None, None, 0, 0)
    with closing(sqlite3.connect(f"file:{cache.as_posix()}?mode=ro", uri=True)) as db:
        meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
        projects = db.execute("SELECT count(*) FROM project").fetchone()[0]
        organizations = db.execute("SELECT count(*) FROM org").fetchone()[0]
    return CordisStatus(meta.get("file"), meta.get("indexed_at"), projects, organizations)


def _website(value: str) -> str | None:
    if not value:
        return None
    url = value if value.lower().startswith(("http://", "https://")) else f"https://{value}"
    try:
        return validate_public_url(url)
    except InvalidUrlError:
        return None


def search_projects(
    paths: AppPaths,
    *,
    keywords: list[str],
    countries: list[str],
    kind: str,
    limit: int,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Ongoing projects matching every keyword, as research items for their coordinator."""
    cache = _cache(paths)
    if not cache.is_file():
        raise SourceError("Load a CORDIS file first.")
    words = [k.casefold().strip() for k in keywords if k.strip()]
    if not words:
        raise SourceError("Enter at least one keyword.")
    today_text = (today or datetime.now(UTC).date()).isoformat()
    # Only fixed SQL fragments and "?" placeholders are joined; values are parameters.
    like = "".join(" AND p.search LIKE ? ESCAPE '\\'" for _ in words)
    sql = BASE_QUERY + like
    params: list[Any] = [today_text]
    for word in words:
        escaped = word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params.append(f"%{escaped}%")
    if countries:
        sql += f" AND o.country IN ({','.join('?' for _ in countries)})"
        params.extend(countries)
    sql += " ORDER BY p.start_date DESC LIMIT ?"
    params.append(limit)
    with closing(sqlite3.connect(f"file:{cache.as_posix()}?mode=ro", uri=True)) as db:
        meta = dict(db.execute("SELECT key, value FROM meta").fetchall())
        rows = db.execute(sql, params).fetchall()
    retrieved_at = meta.get("indexed_at") or datetime.now(UTC).isoformat()
    items = []
    for pid, acronym, title, objective, end_date, org, activity, country, url, city in rows:
        project_url = PROJECT_URL.format(id=pid)
        label = f"{acronym}: {title}" if acronym else title
        excerpt = objective[:600] or title
        items.append(
            {
                "kind": kind,
                "title": f"EU project {label}"[:300],
                "url": project_url,
                "organization": {
                    "name": org,
                    "website": _website(url),
                    "country": country or None,
                    "org_type": ORG_TYPES.get(activity, "other"),
                },
                "location_text": city or None,
                "country": country or None,
                "summary": objective[:2000] or None,
                "deadline_at": None,
                "fit_notes": (
                    f"Coordinator of an EU-funded project running until {end_date}."
                    if end_date
                    else "Coordinator of an EU-funded project."
                ),
                "evidence": [
                    {
                        "source_url": project_url,
                        "source_title": f"CORDIS project {acronym or pid}"[:300],
                        "source_type": "public_dataset",
                        "retrieved_at": retrieved_at,
                        "excerpt": excerpt,
                    }
                ],
            }
        )
    return items
