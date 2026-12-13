"""One-step local setup for every installed MCP-compatible AI client.

Auto-detects and safely wires:
  - Claude Desktop  (macOS / Windows / Linux)
  - Claude Code     (~/.claude.json)
  - Antigravity     (~/.gemini/config/mcp_config.json)
  - Gemini CLI      (~/.gemini/settings.json)
  - Cursor          (~/.cursor/mcp.json)
  - Codex CLI       (~/.codex/config.toml)

Every JSON/TOML edit preserves existing servers and writes a timestamped .bak-* backup
before changing an existing file.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import sys
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable

ALL_CLIENTS = ("claude-desktop", "claude-code", "antigravity", "gemini-cli", "cursor", "codex")


@dataclass
class ClientResult:
    client: str
    label: str
    status: str  # "added" | "updated" | "unchanged" | "skipped" | "dry_run" | "error"
    config_path: Path | None
    detail: str


def resolve_binary(explicit: str | None = None) -> str:
    if explicit:
        return explicit
    found = shutil.which("ostathly")
    if found:
        return found
    argv0 = Path(sys.argv[0])
    if argv0.name.startswith("ostathly") and argv0.exists():
        return str(argv0.resolve())
    home = Path.home()
    if platform.system() == "Windows":
        cand = home / ".local" / "bin" / "ostathly.exe"
    else:
        cand = home / ".local" / "bin" / "ostathly"
    return str(cand) if cand.exists() else "ostathly"


def _claude_desktop_config(home: Path, system: str) -> Path:
    if system == "Darwin":
        return home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"
    if system == "Windows":
        appdata = Path(os.environ.get("APPDATA", str(home / "AppData" / "Roaming")))
        return appdata / "Claude" / "claude_desktop_config.json"
    return home / ".config" / "Claude" / "claude_desktop_config.json"


def _safe_exists(path: Path) -> bool:
    try:
        return path.exists()
    except OSError:
        return False


def _detect_clients(home: Path, system: str) -> dict[str, tuple[str, Path, bool]]:
    """Return {id: (label, config_path, is_detected)}."""
    claude_cfg = _claude_desktop_config(home, system)
    claude_installed = (
        _safe_exists(claude_cfg)
        or _safe_exists(claude_cfg.parent)
        or (system == "Darwin" and _safe_exists(Path("/Applications/Claude.app")))
    )

    claude_code_cfg = home / ".claude.json"
    claude_code_installed = (
        _safe_exists(claude_code_cfg)
        or _safe_exists(home / ".claude")
        or shutil.which("claude") is not None
    )

    agy_cfg = home / ".gemini" / "config" / "mcp_config.json"
    agy_installed = (
        _safe_exists(agy_cfg)
        or _safe_exists(home / ".gemini" / "config")
        or _safe_exists(home / ".gemini" / "antigravity")
    )

    gemini_cfg = home / ".gemini" / "settings.json"
    gemini_installed = (
        _safe_exists(gemini_cfg)
        or shutil.which("gemini") is not None
    )

    cursor_cfg = home / ".cursor" / "mcp.json"
    cursor_installed = (
        _safe_exists(cursor_cfg)
        or _safe_exists(home / ".cursor")
        or (system == "Darwin" and _safe_exists(Path("/Applications/Cursor.app")))
    )

    codex_cfg = home / ".codex" / "config.toml"
    codex_installed = (
        _safe_exists(codex_cfg)
        or _safe_exists(home / ".codex")
        or shutil.which("codex") is not None
    )

    return {
        "claude-desktop": ("Claude Desktop", claude_cfg, claude_installed),
        "claude-code": ("Claude Code", claude_code_cfg, claude_code_installed),
        "antigravity": ("Antigravity", agy_cfg, agy_installed),
        "gemini-cli": ("Gemini CLI", gemini_cfg, gemini_installed),
        "cursor": ("Cursor", cursor_cfg, cursor_installed),
        "codex": ("Codex CLI", codex_cfg, codex_installed),
    }


def _backup_file(path: Path) -> Path | None:
    if not path.exists():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    bak = path.with_name(f"{path.name}.bak-{stamp}")
    shutil.copy2(path, bak)
    return bak


def _merge_json_mcp_server(cfg_path: Path, binary: str, dry_run: bool = False) -> tuple[str, str]:
    """Merge mcpServers.ostathly into a JSON config file without disturbing other servers."""
    data: dict = {}
    if cfg_path.exists():
        raw = cfg_path.read_text(encoding="utf-8").strip()
        if raw:
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError as exc:
                return "error", f"invalid JSON in {cfg_path} ({exc})"
            if not isinstance(parsed, dict):
                return "error", f"unexpected non-object JSON in {cfg_path}"
            data = parsed

    servers = data.setdefault("mcpServers", {})
    if not isinstance(servers, dict):
        return "error", f"'mcpServers' in {cfg_path} is not a JSON object"

    entry = {"command": binary, "args": ["mcp"]}
    existing = servers.get("ostathly")
    if isinstance(existing, dict) and existing.get("command") == binary and existing.get("args") == ["mcp"]:
        return "unchanged", f"already configured in {cfg_path}"

    status = "updated" if "ostathly" in servers else "added"
    if dry_run:
        return "dry_run", f"would be {status} in {cfg_path}"

    bak = _backup_file(cfg_path)
    servers["ostathly"] = entry
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    note = f" (backup: {bak.name})" if bak else ""
    return status, f"{status} in {cfg_path}{note}"


def _merge_codex_toml(cfg_path: Path, binary: str, dry_run: bool = False) -> tuple[str, str]:
    """Idempotently add [mcp_servers.ostathly] to ~/.codex/config.toml."""
    existing = cfg_path.read_text(encoding="utf-8") if cfg_path.exists() else ""
    escaped_bin = binary.replace("\\", "\\\\").replace('"', '\\"')
    block = f'\n[mcp_servers.ostathly]\ncommand = "{escaped_bin}"\nargs = ["mcp"]\n'

    if "[mcp_servers.ostathly]" in existing:
        return "unchanged", f"already configured in {cfg_path}"
    if dry_run:
        return "dry_run", f"would add [mcp_servers.ostathly] to {cfg_path}"

    bak = _backup_file(cfg_path)
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    sep = "" if (not existing or existing.endswith("\n")) else "\n"
    cfg_path.write_text(existing + sep + block, encoding="utf-8")
    note = f" (backup: {bak.name})" if bak else ""
    return "added", f"added in {cfg_path}{note}"


def setup_all_clients(
    *,
    binary: str | None = None,
    clients: Iterable[str] | None = None,
    force_all: bool = False,
    dry_run: bool = False,
    home: Path | None = None,
    system: str | None = None,
) -> list[ClientResult]:
    """Configure detected (or explicitly selected) local MCP AI clients."""
    resolved_home = home or Path.home()
    resolved_system = system or platform.system()
    resolved_bin = resolve_binary(binary)
    detected = _detect_clients(resolved_home, resolved_system)

    requested = set(clients) if clients else None
    results: list[ClientResult] = []

    for cid in ALL_CLIENTS:
        label, cfg_path, is_detected = detected[cid]
        if requested is not None and cid not in requested:
            continue
        if requested is None and not force_all and not is_detected:
            results.append(ClientResult(cid, label, "skipped", cfg_path, "not detected on this computer"))
            continue

        try:
            if cid == "codex":
                status, detail = _merge_codex_toml(cfg_path, resolved_bin, dry_run=dry_run)
            else:
                status, detail = _merge_json_mcp_server(cfg_path, resolved_bin, dry_run=dry_run)
        except OSError as exc:
            status, detail = "error", f"cannot access {cfg_path}: {exc}"

        results.append(ClientResult(cid, label, status, cfg_path, detail))

    return results
