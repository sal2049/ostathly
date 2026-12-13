"""Unit tests for universal local AI client setup (ostathly setup)."""

from __future__ import annotations

import json
from pathlib import Path

from ostathly.setup_clients import ALL_CLIENTS, setup_all_clients


def test_setup_preserves_existing_servers_and_creates_backups(tmp_path: Path) -> None:
    claude_cfg = tmp_path / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    claude_cfg.parent.mkdir(parents=True)
    claude_cfg.write_text(
        json.dumps({"mcpServers": {"other": {"command": "other-bin", "args": []}}, "theme": "dark"}),
        encoding="utf-8",
    )
    agy_cfg = tmp_path / ".gemini" / "config" / "mcp_config.json"
    agy_cfg.parent.mkdir(parents=True)
    agy_cfg.write_text(json.dumps({"mcpServers": {"linear": {"command": "lin"}}}), encoding="utf-8")

    results = setup_all_clients(
        binary="/usr/local/bin/ostathly",
        clients=["claude-desktop", "antigravity"],
        home=tmp_path,
        system="Darwin",
    )
    by_id = {r.client: r for r in results}
    assert by_id["claude-desktop"].status == "added"
    assert by_id["antigravity"].status == "added"

    # Existing servers & settings preserved
    claude_data = json.loads(claude_cfg.read_text(encoding="utf-8"))
    assert claude_data["theme"] == "dark"
    assert claude_data["mcpServers"]["other"] == {"command": "other-bin", "args": []}
    assert claude_data["mcpServers"]["ostathly"] == {"command": "/usr/local/bin/ostathly", "args": ["mcp"]}

    # Backup created next to original
    assert list(claude_cfg.parent.glob("claude_desktop_config.json.bak-*"))

    # Second run is idempotent
    results2 = setup_all_clients(
        binary="/usr/local/bin/ostathly",
        clients=["claude-desktop", "antigravity"],
        home=tmp_path,
        system="Darwin",
    )
    assert all(r.status == "unchanged" for r in results2)


def test_setup_force_all_configures_every_client_including_codex_toml(tmp_path: Path) -> None:
    results = setup_all_clients(
        binary="/opt/ostathly",
        force_all=True,
        home=tmp_path,
        system="Linux",
    )
    assert {r.client for r in results} == set(ALL_CLIENTS)
    assert all(r.status == "added" for r in results)

    # Gemini CLI & Cursor JSONs
    gemini = json.loads((tmp_path / ".gemini" / "settings.json").read_text(encoding="utf-8"))
    assert gemini["mcpServers"]["ostathly"] == {"command": "/opt/ostathly", "args": ["mcp"]}
    cursor = json.loads((tmp_path / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
    assert cursor["mcpServers"]["ostathly"] == {"command": "/opt/ostathly", "args": ["mcp"]}

    # Codex TOML
    codex_text = (tmp_path / ".codex" / "config.toml").read_text(encoding="utf-8")
    assert "[mcp_servers.ostathly]" in codex_text
    assert 'command = "/opt/ostathly"' in codex_text

    # Re-running codex is unchanged
    again = setup_all_clients(binary="/opt/ostathly", clients=["codex"], home=tmp_path, system="Linux")
    assert again[0].status == "unchanged"


def test_setup_dry_run_touches_nothing(tmp_path: Path) -> None:
    results = setup_all_clients(
        binary="/opt/ostathly",
        force_all=True,
        dry_run=True,
        home=tmp_path,
        system="Linux",
    )
    assert all(r.status == "dry_run" for r in results)
    assert not (tmp_path / ".claude.json").exists()
    assert not (tmp_path / ".codex" / "config.toml").exists()
    assert not (tmp_path / "Ostathly").exists()
