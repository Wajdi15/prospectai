from __future__ import annotations

import os
from pathlib import Path

import pytest

from prospectai.config import ConfigError, Settings
from prospectai.paths import (
    DATA_SUBDIRS,
    EXCHANGE_SUBDIRS,
    UnsafeLocationError,
    default_data_root,
    default_exchange_root,
    resolve_paths,
    source_repo_root,
)


def test_default_roots_use_platformdirs_and_differ() -> None:
    data, exchange = default_data_root(), default_exchange_root()
    assert data.name == "ProspectAI"
    assert exchange.name == "ProspectAI-Exchange"
    assert data != exchange


def test_default_roots_are_outside_the_repository() -> None:
    repo = source_repo_root()
    if repo is None:
        pytest.skip("not running from a Git checkout")
    for root in (default_data_root(), default_exchange_root()):
        assert not root.resolve().is_relative_to(repo.resolve())


def test_ensure_creates_all_directories(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "data", exchange_dir=tmp_path / "exchange")
    paths = resolve_paths(settings, repo_root=tmp_path / "repo")
    paths.ensure()
    for name in DATA_SUBDIRS:
        assert (paths.data_root / name).is_dir()
    for name in EXCHANGE_SUBDIRS:
        assert (paths.exchange_root / name).is_dir()
    assert (paths.exchange_root / "README.md").is_file()
    if os.name == "posix":
        assert (paths.data_root.stat().st_mode & 0o777) == 0o700


@pytest.mark.parametrize("which", ["data", "exchange"])
def test_refuses_directories_inside_the_repository(tmp_path: Path, which: str) -> None:
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    inside, outside = repo / "private", tmp_path / "outside"
    settings = Settings(
        data_dir=inside if which == "data" else outside,
        exchange_dir=inside if which == "exchange" else outside / "x",
    )
    with pytest.raises(UnsafeLocationError):
        resolve_paths(settings, repo_root=repo)


def test_refuses_nested_data_and_exchange(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path / "data", exchange_dir=tmp_path / "data" / "exchange")
    with pytest.raises(UnsafeLocationError):
        resolve_paths(settings, repo_root=tmp_path / "repo")


def test_env_overrides(tmp_path: Path) -> None:
    settings = Settings.from_env(
        {"PROSPECTAI_DATA_DIR": str(tmp_path / "d"), "PROSPECTAI_EXCHANGE_DIR": str(tmp_path / "e")}
    )
    assert settings.data_dir == tmp_path / "d"
    assert settings.exchange_dir == tmp_path / "e"


@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "example.com", "::"])
def test_rejects_non_loopback_hosts(host: str) -> None:
    with pytest.raises(ConfigError):
        Settings(host=host)


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "::1", "127.0.0.2"])
def test_accepts_loopback_hosts(host: str) -> None:
    assert Settings(host=host).host == host
