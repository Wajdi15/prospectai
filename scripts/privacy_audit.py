"""Privacy audit for the ProspectAI repository.

Scans the files Git would publish and reports anything that looks like private data:
real email addresses, phone numbers, absolute home-directory paths, secrets, private
file types (databases, CVs, exports) and any term from a local denylist.

Standard library only, so it runs before the project is installed.

Usage:
    python scripts/privacy_audit.py              # tracked + untracked, non-ignored files
    python scripts/privacy_audit.py --staged     # only staged files (pre-commit)
    python scripts/privacy_audit.py --denylist PATH

The denylist is a plain-text file with one term per line (for example your own name
or email). Keep it OUTSIDE the repository. It can also be given through the
PROSPECTAI_PRIVACY_DENYLIST environment variable.

A line that must contain a flagged email address, phone number or home path on purpose
can carry the marker `privacy-audit: allow`. The marker never hides possible secrets.

Limits: binary files (images, archives) are not opened, so metadata such as image EXIF is
not checked; such file types are either forbidden below or must be reviewed by hand.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ALLOW_MARKER = "privacy-audit: allow"
MAX_FILE_BYTES = 1_000_000

FORBIDDEN_SUFFIXES = {
    ".sqlite",
    ".sqlite3",
    ".db",
    ".db-wal",
    ".db-shm",
    ".pdf",
    ".doc",
    ".docx",
    ".odt",
    ".rtf",
    ".csv",
    ".eml",
    ".log",
    ".env",
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".bak",
    ".sqlite-wal",
    ".sqlite-shm",
    ".sqlite3-wal",
    ".sqlite3-shm",
    ".sqlite3-journal",
    ".db-journal",
    ".xls",
    ".xlsx",
    ".ods",
    ".zip",
    ".vcf",
    ".msg",
    ".mbox",
}
FORBIDDEN_NAMES = {"privacy_denylist.txt", "credentials.json", "token.json", "secrets.json"}
# Lockfiles are full of hashes, so instead of a text scan every download URL is checked.
LOCKFILES = {"frontend/package-lock.json"}
NPM_REGISTRY = "https://registry.npmjs.org/"
# Folders that hold dependencies or build output, never project data.
IGNORED_TREE_PARTS = {
    "node_modules",
    ".venv",
    "venv",
    "dist",
    "build",
    ".git",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
}

# Domains reserved for documentation (RFC 2606 / RFC 6761) and no-reply addresses.
ALLOWED_EMAIL_DOMAINS = re.compile(
    r"(^|\.)(example\.(com|org|net)|example|test|invalid|localhost|users\.noreply\.github\.com)$",
    re.IGNORECASE,
)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@([A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+)")
PHONE_RE = re.compile(r"(?<![\w+])\+\d{1,3}[\s.-]?\(?\d{1,4}\)?(?:[\s.-]?\d{2,4}){2,4}(?!\w)")
# National formats without a country code: "0X XX XX XX XX" (French style), "(XXX) XXX-XXXX".
NATIONAL_PHONE_RE = re.compile(
    r"(?<![\w.+-])(?:0[1-9](?:[\s.-]\d{2}){4}|\(\d{3}\)\s?\d{3}[\s.-]\d{4})(?![\w-])"
)
# Fictional ranges: UK Ofcom drama numbers (020 7946 0xxx, 07700 900xxx) and North
# American 555-01xx.
FICTIONAL_PHONE_RE = re.compile(r"(7946\s?0\d{3}|7700\s?900\d{3}|555[\s.-]?01\d\d)")
HOME_PATH_RE = re.compile(
    r"(?:[A-Za-z]:\\\\?Users\\\\?|/home/|/Users/)([A-Za-z0-9._-]+)", re.IGNORECASE
)
PLACEHOLDER_USERS = {
    "you",
    "user",
    "username",
    "your-name",
    "yourname",
    "name",
    "runner",
    "example",
    "public",
    "default",
    "shared",
    "me",
    "alex",
    "<user>",
    "%username%",
    "x",
}
_BEGIN = "-----BEGIN"
SECRET_PATTERNS = [
    ("private key block", re.compile(_BEGIN + r" (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
    ("Anthropic key", re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}")),
    ("OpenAI-style key", re.compile(r"\bsk-[A-Za-z0-9]{32,}\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b")),
    (
        "generic credential assignment",
        re.compile(
            r"(?i)\b(api[_-]?key|secret|password|token)\b\s*[:=]\s*['\"][A-Za-z0-9_\-/+=]{16,}['\"]"
        ),
    ),
]


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    kind: str
    detail: str

    def __str__(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{where}: {self.kind}: {self.detail}"


def git(repo: Path, *args: str) -> list[str]:
    # git is resolved from PATH on purpose; arguments are fixed strings.
    command = ["git", *args]
    result = subprocess.run(
        command, cwd=repo, capture_output=True, text=True, check=True, encoding="utf-8"
    )
    return [line for line in result.stdout.splitlines() if line.strip()]


def git_paths(repo: Path, *args: str) -> list[str]:
    """Paths printed by git, NUL-separated and unquoted, so non-ASCII names stay readable."""
    # git is resolved from PATH on purpose; arguments are fixed strings.
    command = ["git", "-c", "core.quotePath=false", *args, "-z"]
    result = subprocess.run(command, cwd=repo, capture_output=True, check=True)
    return [p for p in result.stdout.decode("utf-8", errors="surrogateescape").split("\0") if p]


def candidate_files(repo: Path, staged: bool) -> list[str]:
    if staged:
        return git_paths(repo, "diff", "--cached", "--name-only", "--diff-filter=ACMR")
    return git_paths(repo, "ls-files", "--cached", "--others", "--exclude-standard")


def decode_text(data: bytes) -> str | None:
    """Text of a file, or None for binary data. UTF-16 files are decoded, not skipped."""
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace")
    head = data[:4096]
    if len(head) >= 8:
        for codec, zeros in (("utf-16-le", head[1::2]), ("utf-16-be", head[0::2])):
            if zeros.count(0) >= 0.9 * len(zeros):
                return data.decode(codec, errors="replace")
    if b"\x00" in head:
        return None
    return data.decode("utf-8-sig", errors="replace")


def check_lockfile(rel: str, text: str) -> list[Finding]:
    try:
        lock = json.loads(text)
    except ValueError:
        return [Finding(rel, 0, "lockfile", "not valid JSON")]
    packages = lock.get("packages") or {}
    urls = {
        str(entry["resolved"])
        for entry in packages.values()
        if isinstance(entry, dict) and entry.get("resolved")
    }
    return [
        Finding(rel, 0, "lockfile source", url)
        for url in sorted(urls)
        if not url.startswith(NPM_REGISTRY)
    ]


def ignored_private_files(repo: Path) -> list[str]:
    """Private file types that sit inside the repo folder even though Git ignores them."""
    files = git(repo, "ls-files", "--others", "--ignored", "--exclude-standard")
    found = []
    for name in files:
        parts = set(Path(name).parts)
        if parts & IGNORED_TREE_PARTS:
            continue
        if Path(name).suffix.lower() in {".sqlite", ".sqlite3", ".db", ".pdf", ".docx", ".eml"}:
            found.append(name)
    return found


def load_denylist(path: str | None) -> list[str]:
    path = path or os.environ.get("PROSPECTAI_PRIVACY_DENYLIST")
    if not path:
        return []
    terms = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        term = raw.strip()
        if term and not term.startswith("#") and len(term) >= 3:
            terms.append(term.lower())
    return terms


def personal_data(rel: str, number: int, line: str) -> list[Finding]:
    findings = []
    for match in EMAIL_RE.finditer(line):
        if not ALLOWED_EMAIL_DOMAINS.search(match.group(1)):
            findings.append(Finding(rel, number, "email address", match.group(0)))
    for pattern in (PHONE_RE, NATIONAL_PHONE_RE):
        for match in pattern.finditer(line):
            if not FICTIONAL_PHONE_RE.search(match.group(0)):
                findings.append(Finding(rel, number, "phone number", match.group(0)))
    for match in HOME_PATH_RE.finditer(line):
        # "/home/" in the path of a web address (https://example.org/home/page) is not a folder.
        token_start = max(line.rfind(c, 0, match.start()) for c in " \t\"'(<`[") + 1
        if "://" in line[token_start : match.start()]:
            continue
        if match.group(1).lower() not in PLACEHOLDER_USERS:
            findings.append(Finding(rel, number, "home directory path", match.group(0)))
    return findings


def scan_text(rel: str, text: str, denylist: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if ALLOW_MARKER not in line:
            findings.extend(personal_data(rel, number, line))
        for label, pattern in SECRET_PATTERNS:
            if pattern.search(line):
                findings.append(Finding(rel, number, "possible secret", label))
        lowered = line.lower()
        for term in denylist:
            if term in lowered:
                findings.append(Finding(rel, number, "denylisted term", "(term hidden)"))
    return findings


def audit(repo: Path, staged: bool, denylist: list[str]) -> list[Finding]:
    findings: list[Finding] = []
    deleted = set() if staged else set(git_paths(repo, "ls-files", "--deleted"))
    for rel in candidate_files(repo, staged):
        path = repo / rel
        posix = Path(rel).as_posix()
        for term in denylist:
            if term in posix.lower():
                findings.append(Finding(posix, 0, "denylisted term in file name", "(term hidden)"))
        if path.is_symlink() or not path.is_file():
            if rel not in deleted:
                findings.append(Finding(posix, 0, "not checked", "not a readable regular file"))
            continue
        name = path.name.lower()
        if path.suffix.lower() in FORBIDDEN_SUFFIXES or name in FORBIDDEN_NAMES:
            findings.append(Finding(posix, 0, "private file type", "must not be committed"))
            continue
        size = path.stat().st_size
        if size > MAX_FILE_BYTES:
            findings.append(Finding(posix, 0, "large file", f"{size} bytes"))
            continue
        text = decode_text(path.read_bytes())
        if text is None:
            continue  # binary asset
        if posix in LOCKFILES:
            findings.extend(check_lockfile(posix, text))
        else:
            findings.extend(scan_text(posix, text, denylist))
    if not staged:
        for rel in ignored_private_files(repo):
            findings.append(
                Finding(
                    rel,
                    0,
                    "private data inside repo folder",
                    "ignored by Git but should live in the app-data directory",
                )
            )
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--staged", action="store_true", help="audit staged files only")
    parser.add_argument("--denylist", help="file with private terms, one per line")
    parser.add_argument("--repo", default=Path(__file__).resolve().parent.parent, type=Path)
    args = parser.parse_args(argv)

    findings = audit(args.repo, args.staged, load_denylist(args.denylist))
    if findings:
        print(f"Privacy audit FAILED: {len(findings)} finding(s)")
        for finding in findings:
            print(f"  - {finding}")
        return 1
    print("Privacy audit passed: no private data patterns found.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
