"""The repository privacy audit (scripts/privacy_audit.py) on throwaway Git repositories.

Flagged values are assembled at run time, so this file itself passes the audit.
"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "privacy_audit.py"
PERSONAL = "someone" + "@" + "mail.com"  # a webmail domain, not reserved for examples
GIT = shutil.which("git") or "git"
pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


@pytest.fixture(scope="module")
def audit_module() -> ModuleType:
    spec = importlib.util.spec_from_file_location("privacy_audit", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    subprocess.run([GIT, "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def kinds(module: ModuleType, repo: Path, staged: bool = False, deny: list[str] | None = None):
    return {(f.path, f.kind) for f in module.audit(repo, staged, deny or [])}


def test_non_ascii_names_and_utf16_files_are_scanned(audit_module: ModuleType, repo: Path) -> None:
    (repo / "notes_zoé.md").write_text(f"Write to {PERSONAL}", encoding="utf-8")
    (repo / "export.txt").write_text(f"Contact {PERSONAL}", encoding="utf-16")
    (repo / "raw16.txt").write_bytes(f"Contact {PERSONAL}".encode("utf-16-le"))
    found = kinds(audit_module, repo)
    assert ("notes_zoé.md", "email address") in found
    assert ("export.txt", "email address") in found
    assert ("raw16.txt", "email address") in found
    subprocess.run([GIT, "add", "-A"], cwd=repo, check=True)
    assert ("notes_zoé.md", "email address") in kinds(audit_module, repo, staged=True)


def test_national_phone_formats_are_flagged_but_fictional_ranges_pass(
    audit_module: ModuleType, repo: Path
) -> None:
    french = " ".join(["06", "12", "34", "56", "78"])
    american = "(212) " + "555-" + "7334"
    fictional = "+44 20 7946 0123 and +44 7700 900123"
    (repo / "a.md").write_text(f"{french}\n{american}\n{fictional}\n", encoding="utf-8")
    phones = [f for f in audit_module.audit(repo, False, []) if f.kind == "phone number"]
    assert [f.line for f in phones] == [1, 2]


def test_home_folders_are_flagged_but_web_addresses_are_not(
    audit_module: ModuleType, repo: Path
) -> None:
    folder = "/" + "home/" + "samsample/projects"
    url = "https://example.org/web/guest/" + "home/" + "docweb/1"
    (repo / "a.md").write_text(f"{folder}\nsee <{url}>\n'{url}'\n", encoding="utf-8")
    homes = [f for f in audit_module.audit(repo, False, []) if f.kind == "home directory path"]
    assert [f.line for f in homes] == [1]


def test_allow_marker_never_hides_secrets(audit_module: ModuleType, repo: Path) -> None:
    secret = "api_key = '" + "A1b2C3d4" * 3 + "'"
    (repo / "a.py").write_text(f"{secret}  # privacy-audit: allow\n", encoding="utf-8")
    (repo / "b.py").write_text(f"x = '{PERSONAL}'  # privacy-audit: allow\n", encoding="utf-8")
    found = kinds(audit_module, repo)
    assert ("a.py", "possible secret") in found
    assert not any(path == "b.py" for path, _ in found)


def test_private_file_types_and_denylisted_file_names(audit_module: ModuleType, repo: Path) -> None:
    for name in ("contacts.vcf", "leads.xlsx", "cordis.zip", "app.sqlite3-wal"):
        (repo / name).write_bytes(b"\x00binary")
    (repo / "notes-for-zorblax.md").write_text("nothing here", encoding="utf-8")
    found = kinds(audit_module, repo, deny=["zorblax"])
    for name in ("contacts.vcf", "leads.xlsx", "cordis.zip", "app.sqlite3-wal"):
        assert (name, "private file type") in found
    assert ("notes-for-zorblax.md", "denylisted term in file name") in found


def test_lockfile_must_resolve_from_the_npm_registry(audit_module: ModuleType, repo: Path) -> None:
    lock = repo / "frontend" / "package-lock.json"
    lock.parent.mkdir()
    packages = {
        "node_modules/a": {"resolved": "https://registry.npmjs.org/a/-/a-1.0.0.tgz"},
        "node_modules/b": {"resolved": "https://evil.example.com/b-1.0.0.tgz"},
    }
    lock.write_text(json.dumps({"packages": packages}), encoding="utf-8")
    found = [f for f in audit_module.audit(repo, False, []) if f.kind == "lockfile source"]
    assert [f.detail for f in found] == ["https://evil.example.com/b-1.0.0.tgz"]


def test_the_repository_itself_passes(audit_module: ModuleType) -> None:
    assert audit_module.audit(SCRIPT.parents[1], False, []) == []
