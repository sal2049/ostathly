"""Encrypted local session vault.

Only Blackboard cookies for the university's canonical host are stored, encrypted with a
Fernet key kept in the OS keychain (macOS Keychain via `keyring`). Passwords are never seen.
A metadata-only event log (no cookie values) records session lifetimes for measurement.
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from ..config import Settings
from ..errors import IdentityMismatch, SessionMissing
from ..timeutil import now_utc, to_iso

KEYRING_SERVICE = "ostathly"
KEYRING_USER = "vault-key"


def identity_hash(user_id: str, base_url: str) -> str:
    return hashlib.sha256(f"{user_id}|{base_url}".encode()).hexdigest()


def parse_bbrouter(value: str | None) -> dict[str, str]:
    """BbRouter looks like 'expires:1700000000,id:...,timeout:10800,...,xsrf:...'."""
    out: dict[str, str] = {}
    if not value:
        return out
    for part in value.split(","):
        if ":" in part:
            k, v = part.split(":", 1)
            out[k.strip()] = v.strip()
    return out


def host_matches(cookie_domain: str, host: str) -> bool:
    """True when a cookie set for `cookie_domain` is sent to exactly `host` (or its parent domain cookie)."""
    d = (cookie_domain or "").lstrip(".").lower()
    h = host.lower()
    return bool(d) and (h == d or h.endswith("." + d)) and _not_public_suffix(d)


def _not_public_suffix(domain: str) -> bool:
    # Refuse cookies scoped to broad parents like "edu.sa" or "blackboard.com".
    broad = {"edu.sa", "com.sa", "sa", "com", "blackboard.com"}
    return domain not in broad


def filter_cookies(cookies: list[dict[str, Any]], host: str) -> list[dict[str, Any]]:
    keep = []
    for c in cookies:
        if host_matches(c.get("domain", ""), host):
            keep.append(
                {
                    k: c.get(k)
                    for k in ("name", "value", "domain", "path", "expires", "httpOnly", "secure", "sameSite")
                }
            )
    return keep


@dataclass
class SessionRecord:
    university_id: str
    base_url: str
    host: str
    cookies: list[dict[str, Any]]
    user_agent: str
    bb_user_id: str
    display_name: str
    identity_hash: str
    minted_at: str
    last_verified_at: str
    meta: dict[str, Any] = field(default_factory=dict)

    def cookie(self, name: str) -> str | None:
        for c in self.cookies:
            if c.get("name") == name:
                return c.get("value")
        return None

    def bbrouter_info(self) -> dict[str, str]:
        info = parse_bbrouter(self.cookie("BbRouter"))
        return {k: info[k] for k in ("expires", "timeout") if k in info}

    def xsrf_token(self) -> str | None:
        return parse_bbrouter(self.cookie("BbRouter")).get("xsrf")

    def public_view(self) -> dict[str, Any]:
        """Safe to show the model or the user: no cookie values."""
        return {
            "university_id": self.university_id,
            "base_url": self.base_url,
            "display_name": self.display_name,
            "minted_at": self.minted_at,
            "last_verified_at": self.last_verified_at,
            "cookie_names": sorted({c["name"] for c in self.cookies}),
            "blackboard_session_hint": self.bbrouter_info(),
        }


class _KeyProvider:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._key: bytes | None = None

    def get(self) -> bytes:
        if self._key:
            return self._key
        backend = os.environ.get("OSTATHLY_KEY_BACKEND", "keyring")
        if backend == "keyring":
            try:
                import keyring

                existing = keyring.get_password(KEYRING_SERVICE, KEYRING_USER)
                if existing:
                    self._key = existing.encode()
                    return self._key
                new = Fernet.generate_key()
                keyring.set_password(KEYRING_SERVICE, KEYRING_USER, new.decode())
                if keyring.get_password(KEYRING_SERVICE, KEYRING_USER) == new.decode():
                    self._key = new
                    return new
            except Exception:  # no usable keychain backend (e.g. headless Linux)
                pass
        self._key = self._file_key()
        return self._key

    def _file_key(self) -> bytes:
        path = self.settings.home / "vault.key"
        if path.exists():
            return path.read_bytes().strip()
        self.settings.ensure_dirs()
        key = Fernet.generate_key()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(key)
        return key


class SessionStore:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._keys = _KeyProvider(settings)

    def _path(self, university_id: str) -> Path:
        safe = "".join(ch for ch in university_id if ch.isalnum() or ch in "-_.")
        return self.settings.sessions_dir / f"{safe}.enc"

    def save(self, record: SessionRecord, *, expect_identity: str | None = None) -> None:
        if expect_identity and expect_identity != record.identity_hash:
            raise IdentityMismatch("This login belongs to a different Blackboard account than the saved one.")
        self.settings.ensure_dirs()
        token = Fernet(self._keys.get()).encrypt(json.dumps(asdict(record)).encode())
        path = self._path(record.university_id)
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(token)
        tmp.replace(path)

    def load(self, university_id: str) -> SessionRecord:
        path = self._path(university_id)
        if not path.exists():
            raise SessionMissing(
                f"Not connected to {university_id}.",
                action="Call connect_university, or run `ostathly login " + university_id + "` in a terminal.",
            )
        try:
            data = json.loads(Fernet(self._keys.get()).decrypt(path.read_bytes()))
        except InvalidToken:
            raise SessionMissing("Saved session could not be decrypted (key changed). Log in again.")
        return SessionRecord(**data)

    def exists(self, university_id: str) -> bool:
        return self._path(university_id).exists()

    def delete(self, university_id: str) -> bool:
        path = self._path(university_id)
        if path.exists():
            path.unlink()
            return True
        return False

    def connected(self) -> list[str]:
        if not self.settings.sessions_dir.exists():
            return []
        return sorted(p.stem for p in self.settings.sessions_dir.glob("*.enc"))

    def touch_verified(self, record: SessionRecord) -> None:
        record.last_verified_at = to_iso(now_utc())
        self.save(record)

    # --- metadata-only lifetime log -------------------------------------------------
    def log_event(self, university_id: str, event: str, **fields: Any) -> None:
        self.settings.ensure_dirs()
        safe = {k: v for k, v in fields.items() if k not in {"cookies", "value", "xsrf"}}
        line = json.dumps({"at": to_iso(now_utc()), "university": university_id, "event": event, **safe})
        fd = os.open(self.settings.session_log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")

    def read_events(self, university_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        if not self.settings.session_log.exists():
            return []
        out = []
        for line in self.settings.session_log.read_text(encoding="utf-8").splitlines():
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            if university_id is None or ev.get("university") == university_id:
                out.append(ev)
        return out[-limit:]
