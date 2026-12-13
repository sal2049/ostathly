"""File helpers: safe names, no-overwrite saving, and the guard for submitting a local file."""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
from pathlib import Path
from typing import Any

from .config import Settings
from .errors import InvalidInput, NotFound
from .state import State
from .timeutil import now_utc, to_iso

SUBMIT_EXTENSIONS = {
    ".docx", ".doc", ".pdf", ".pptx", ".ppt", ".xlsx", ".xls", ".csv", ".txt", ".md", ".rtf", ".zip",
    ".png", ".jpg", ".jpeg", ".py", ".java", ".c", ".cpp", ".h", ".js", ".ts", ".html", ".css", ".sql", ".ipynb",
}
MAX_SUBMIT_BYTES = 25 * 1024 * 1024
MIME_BY_EXT = {
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".pdf": "application/pdf",
    ".zip": "application/zip",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}


def safe_name(name: str, default: str = "file") -> str:
    """A plain file name: no directories, control characters or leading dots."""
    base = os.path.basename((name or "").replace("\\", "/"))
    base = re.sub(r"[/:*?\"<>|\x00-\x1f]", "_", base).strip().lstrip(".")
    return base[:150] or default


def unique_path(directory: Path, name: str) -> Path:
    """`name` inside `directory`, adding ' (2)', ' (3)'… instead of overwriting."""
    directory.mkdir(parents=True, exist_ok=True)
    candidate = directory / name
    stem, suffix = candidate.stem, candidate.suffix
    n = 2
    while candidate.exists():
        candidate = directory / f"{stem} ({n}){suffix}"
        n += 1
    return candidate


def save_download(settings: Settings, folder: str, filename: str, data: bytes) -> dict[str, Any]:
    target_dir = settings.downloads_dir / safe_name(folder, "course")
    path = unique_path(target_dir, safe_name(filename))
    path.write_bytes(data)
    return {
        "saved_to": str(path),
        "uri": path.resolve().as_uri(),
        "size": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


def _hidden(parts: tuple[str, ...]) -> bool:
    return any(p.startswith(".") for p in parts)


def check_submit_path(settings: Settings, raw: str) -> Path:
    """Guard: the assistant may only stage ordinary documents the student keeps in usual folders."""
    if not raw or "\x00" in raw:
        raise InvalidInput("Give the path of the file to submit.")
    given = Path(raw).expanduser()
    if not given.is_absolute():
        raise InvalidInput("Use the full path of the file (for example ~/Documents/report.docx).")
    roots = [r.resolve() for r in settings.submit_roots if r.exists()]
    # Check allowed roots before touching the filesystem so outside paths never leak existence.
    candidate = given.resolve(strict=False)
    pre_root = next((r for r in roots if candidate == r or r in candidate.parents), None)
    if pre_root is None:
        allowed = ", ".join(str(r) for r in settings.submit_roots)
        raise InvalidInput(f"For safety, only files inside these folders can be submitted: {allowed}")
    if _hidden(candidate.relative_to(pre_root).parts):
        raise InvalidInput("Hidden files and files inside hidden folders cannot be submitted.")
    if given.is_symlink():
        raise InvalidInput("Symbolic links cannot be submitted; pick the real file.")
    if not given.exists():
        raise NotFound(f"File not found: {given}")
    real = given.resolve(strict=True)
    if not real.is_file():
        raise InvalidInput("That path is not a file.")
    root = next((r for r in roots if real == r or r in real.parents), None)
    if root is None:
        allowed = ", ".join(str(r) for r in settings.submit_roots)
        raise InvalidInput(f"For safety, only files inside these folders can be submitted: {allowed}")
    if _hidden(real.relative_to(root).parts):
        raise InvalidInput("Hidden files and files inside hidden folders cannot be submitted.")
    if real.suffix.lower() not in SUBMIT_EXTENSIONS:
        raise InvalidInput(f"'{real.suffix or 'no extension'}' files cannot be submitted through Ostathly.")
    size = real.stat().st_size
    if size == 0 or size > MAX_SUBMIT_BYTES:
        raise InvalidInput("File must be between 1 byte and 25 MB.")
    return real


def stage_local_file(settings: Settings, state: State, raw_path: str) -> dict[str, Any]:
    """Copy a student-chosen file into the generated-files area so it can go through the submit review."""
    real = check_submit_path(settings, raw_path)
    settings.ensure_dirs()
    file_id = "file_" + secrets.token_urlsafe(9)
    dest = settings.output_dir / f"{file_id[5:]}-{safe_name(real.name)}"
    shutil.copyfile(real, dest)
    data = dest.read_bytes()
    info = {
        "file_id": file_id,
        "filename": safe_name(real.name),
        "path": str(dest),
        "original_path": str(real),
        "uri": dest.resolve().as_uri(),
        "size": len(data),
        "mime": MIME_BY_EXT.get(real.suffix.lower(), "application/octet-stream"),
        "kind": "local",
        "sha256": hashlib.sha256(data).hexdigest(),
        "created_at": to_iso(now_utc()),
    }
    state.add_file(file_id, info)
    return info
