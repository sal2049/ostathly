"""Runtime settings, read from the environment. No secrets live here."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    home: Path
    output_dir: Path
    downloads_dir: Path
    submit_roots: tuple[Path, ...]
    rate_per_second: float
    burst: int
    max_in_flight: int
    keepalive_minutes: int
    enable_submit: bool

    @property
    def sessions_dir(self) -> Path:
        return self.home / "sessions"

    @property
    def profiles_dir(self) -> Path:
        return self.home / "profiles"

    @property
    def state_file(self) -> Path:
        return self.home / "state.json"

    @property
    def session_log(self) -> Path:
        return self.home / "session-log.jsonl"

    def ensure_dirs(self) -> None:
        for d in (self.home, self.sessions_dir, self.profiles_dir, self.output_dir, self.downloads_dir):
            d.mkdir(parents=True, exist_ok=True)
        for d in (self.home, self.sessions_dir, self.profiles_dir):
            try:
                d.chmod(0o700)
            except OSError:
                pass


def load_settings() -> Settings:
    home = Path(os.environ.get("OSTATHLY_HOME", "~/.ostathly")).expanduser()
    output = Path(os.environ.get("OSTATHLY_OUTPUT_DIR", "~/Ostathly/Generated")).expanduser()
    downloads = Path(os.environ.get("OSTATHLY_DOWNLOADS_DIR", "~/Ostathly/Downloads")).expanduser()
    roots_env = os.environ.get("OSTATHLY_SUBMIT_ROOTS")
    if roots_env:
        roots = tuple(Path(p).expanduser() for p in roots_env.split(os.pathsep) if p.strip())
    else:
        roots = tuple(Path(p).expanduser() for p in ("~/Ostathly", "~/Documents", "~/Desktop", "~/Downloads"))
    return Settings(
        home=home,
        output_dir=output,
        downloads_dir=downloads,
        submit_roots=roots,
        rate_per_second=float(os.environ.get("OSTATHLY_RATE_PER_SEC", "5")),
        burst=int(os.environ.get("OSTATHLY_BURST", "10")),
        max_in_flight=int(os.environ.get("OSTATHLY_MAX_IN_FLIGHT", "4")),
        keepalive_minutes=int(os.environ.get("OSTATHLY_KEEPALIVE_MINUTES", "45")),
        enable_submit=_bool("OSTATHLY_ENABLE_SUBMIT", True),
    )
