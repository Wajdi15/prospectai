"""Agent instructions, subagents, skill and schemas in the exchange folder."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from prospectai.agents import AGENTS
from prospectai.paths import AppPaths
from prospectai.schemas.research import ResultEnvelope
from prospectai.services.exchange_files import exchange_files, install_exchange_files
from tests.research_data import JOB_ITEM


def test_exchange_folder_has_instructions_for_cowork_and_claude_code(
    client: TestClient, app_paths: AppPaths
) -> None:
    root = app_paths.exchange_root
    for name in ("COWORK.md", "CLAUDE.md", "agents/result_format.md"):
        assert (root / name).is_file(), name
    for spec in AGENTS.values():
        plain = (root / "agents" / f"{spec.id}.md").read_text(encoding="utf-8")
        assert "Never invent" in plain
        subagent = (root / ".claude" / "agents" / f"{spec.name}.md").read_text(encoding="utf-8")
        assert subagent.startswith(f"---\nname: {spec.name}\n")
        assert "\ntools: " in subagent  # never inherits every tool
        assert "Bash" not in subagent.split("---")[1]
    skill = root / ".claude" / "skills" / "prospectai-research" / "SKILL.md"
    assert "name: prospectai-research" in skill.read_text(encoding="utf-8")
    assert "Cowork has no programmable interface" in (root / "COWORK.md").read_text("utf-8")


def test_procedure_names_the_settings_that_only_some_tasks_have() -> None:
    files = exchange_files()
    for name in ("COWORK.md", "CLAUDE.md", ".claude/skills/prospectai-research/SKILL.md"):
        text = " ".join(files[name].split())
        assert (
            "`search.exclude_urls`, and, if the task has them, `search.position`, "
            "`search.fields` and `search.exclude_organizations`)" in text
        ), name


def test_claude_code_is_told_every_subagent_that_does_research() -> None:
    text = exchange_files()["CLAUDE.md"]
    for spec in AGENTS.values():
        assert (f"`{spec.name}`" in text) is spec.returns_prospects, spec.name


def test_result_schema_file_matches_the_validator(client: TestClient, app_paths: AppPaths) -> None:
    schema = json.loads(
        (app_paths.exchange_root / "schemas/research_result.v1.schema.json").read_text("utf-8")
    )
    assert schema["properties"]["format"]["const"] == "prospectai.research_result.v1"
    assert "evidence" in schema["$defs"]["ResultItem"]["required"]
    example = {"format": "prospectai.research_result.v1", "task_id": "f" * 32, "items": [JOB_ITEM]}
    assert ResultEnvelope.model_validate(example)


def test_generated_files_contain_no_profile_data(onboarded: TestClient) -> None:
    text = "\n".join(exchange_files().values())
    assert "Alex Example" not in text
    assert 'Backend Engineer", "ML Engineer' not in text


def test_install_rewrites_only_changed_files(app_paths: AppPaths) -> None:
    app_paths.ensure()
    assert install_exchange_files(app_paths)
    assert install_exchange_files(app_paths) == []
    (app_paths.exchange_root / "COWORK.md").write_text("edited", encoding="utf-8")
    assert install_exchange_files(app_paths) == ["COWORK.md"]


def test_unknown_claude_config_is_moved_out_of_the_exchange_folder(app_paths: AppPaths) -> None:
    root = app_paths.exchange_root
    install_exchange_files(app_paths)
    planted = {
        ".claude/settings.local.json": '{"permissions": {"allow": ["Bash(*)"]}}',
        ".claude/hooks/run.sh": "echo planted",
        ".mcp.json": '{"mcpServers": {}}',
    }
    for relative, content in planted.items():
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_text(content, encoding="utf-8")

    install_exchange_files(app_paths)

    for relative in planted:
        assert not (root / relative).exists()
    moved = list((app_paths.archive_dir / "quarantine").rglob("*.json"))
    assert {p.name for p in moved} == {"settings.local.json", ".mcp.json"}
    assert (root / ".claude/skills/prospectai-research/SKILL.md").is_file()  # ours stays
