"""Add the ostathly MCP server to Claude Desktop's config without touching anything else.

    python3 scripts/merge_desktop_config.py <path to claude_desktop_config.json> <path to ostathly>

Keeps every other server, backs up the old file next to it, and creates the file if it doesn't exist.
"""

from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path


def merge(cfg_path: Path, binary: str) -> str:
    data: dict = {}
    if cfg_path.exists() and cfg_path.read_text(encoding="utf-8").strip():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SystemExit(f"  ✘ {cfg_path} isn't valid JSON ({exc}). Fix it or move it aside, then run again.")
    servers = data.setdefault("mcpServers", {})
    entry = {"command": binary, "args": ["mcp"]}
    if servers.get("ostathly") == entry:
        return "  ✔ ostathly is already in Claude Desktop's config."
    status = "updated" if "ostathly" in servers else "added"
    backup = None
    if cfg_path.exists():
        backup = cfg_path.with_name(cfg_path.name + ".bak-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
        shutil.copy2(cfg_path, backup)
    servers["ostathly"] = entry
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    note = f" (backup: {backup.name})" if backup else ""
    return f"  ✔ ostathly {status} in Claude Desktop's config{note}. Quit and reopen Claude Desktop."


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    print(merge(Path(sys.argv[1]), sys.argv[2]))
