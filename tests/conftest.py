from __future__ import annotations

import os

import pytest

os.environ["OSTATHLY_KEY_BACKEND"] = "file"

from ostathly.blackboard.http import reset_limits  # noqa: E402
from ostathly.config import load_settings  # noqa: E402
from ostathly.session.store import SessionRecord, SessionStore, identity_hash  # noqa: E402

BASE = "https://uoh.blackboard.com"


@pytest.fixture(autouse=True)
def _isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("OSTATHLY_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("OSTATHLY_OUTPUT_DIR", str(tmp_path / "out"))
    monkeypatch.setenv("OSTATHLY_DOWNLOADS_DIR", str(tmp_path / "downloads"))
    monkeypatch.setenv("OSTATHLY_SUBMIT_ROOTS", str(tmp_path / "submit-roots"))
    monkeypatch.setenv("OSTATHLY_KEEPALIVE_MINUTES", "0")
    monkeypatch.setenv("OSTATHLY_RATE", "1000")
    monkeypatch.setenv("OSTATHLY_BURST", "1000")
    reset_limits()
    yield
    reset_limits()


@pytest.fixture
def settings():
    s = load_settings()
    s.ensure_dirs()
    return s


@pytest.fixture
def store(settings):
    return SessionStore(settings)


def make_record(user_id: str = "_42_1") -> SessionRecord:
    return SessionRecord(
        university_id="uoh",
        base_url=BASE,
        host="uoh.blackboard.com",
        cookies=[
            {"name": "BbRouter", "value": "expires:1900000000,id:abc,timeout:10800,xsrf:tok123", "domain": "uoh.blackboard.com", "path": "/"},
            {"name": "JSESSIONID", "value": "j1", "domain": "uoh.blackboard.com", "path": "/"},
        ],
        user_agent="TestUA/1.0",
        bb_user_id=user_id,
        display_name="Test Student",
        identity_hash=identity_hash(user_id, BASE),
        minted_at="2026-11-03T10:00:00+00:00",
        last_verified_at="2026-11-03T10:00:00+00:00",
    )


@pytest.fixture
def record():
    return make_record()


@pytest.fixture
def saved(store, record):
    store.save(record)
    return record
