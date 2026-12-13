"""Small local state: seen item ids, preferences, generated-file index. No course content."""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Any


class State:
    def __init__(self, path: Path) -> None:
        self.path = path
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {}
        if path.exists():
            try:
                self._data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                self._data = {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(self._data, fh, ensure_ascii=False)
        tmp.replace(self.path)

    def _uni(self, university_id: str) -> dict[str, Any]:
        return self._data.setdefault("universities", {}).setdefault(university_id, {})

    # whats_new
    def last_whats_new(self, university_id: str) -> str | None:
        return self._uni(university_id).get("last_whats_new")

    def mark_whats_new(self, university_id: str, at_iso: str, item_ids: list[str]) -> None:
        with self._lock:
            u = self._uni(university_id)
            u["last_whats_new"] = at_iso
            seen = u.setdefault("seen", {})
            for i in item_ids:
                seen.setdefault(i, at_iso)
            self._save()

    def seen(self, university_id: str) -> set[str]:
        return set(self._uni(university_id).get("seen", {}))

    # submit opt-out
    def submit_disabled(self, university_id: str, course_id: str) -> bool:
        return course_id in self._uni(university_id).get("submit_disabled", [])

    def set_submit_enabled(self, university_id: str, course_id: str, enabled: bool) -> None:
        with self._lock:
            lst = set(self._uni(university_id).get("submit_disabled", []))
            (lst.discard if enabled else lst.add)(course_id)
            self._uni(university_id)["submit_disabled"] = sorted(lst)
            self._save()

    # generated files
    def add_file(self, file_id: str, info: dict[str, Any]) -> None:
        with self._lock:
            self._data.setdefault("files", {})[file_id] = info
            self._save()

    def get_file(self, file_id: str) -> dict[str, Any] | None:
        return self._data.get("files", {}).get(file_id)

    def remove_file(self, file_id: str) -> dict[str, Any] | None:
        with self._lock:
            info = self._data.get("files", {}).pop(file_id, None)
            self._save()
            return info

    def forget_university(self, university_id: str) -> None:
        with self._lock:
            self._data.get("universities", {}).pop(university_id, None)
            self._save()
