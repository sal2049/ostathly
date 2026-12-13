import json

import pytest

from ostathly.errors import IdentityMismatch, SessionMissing
from ostathly.session.store import filter_cookies, parse_bbrouter

from .conftest import make_record


def test_roundtrip_is_encrypted(store, settings, record):
    store.save(record)
    raw = (settings.sessions_dir / "uoh.enc").read_bytes()
    assert b"BbRouter" not in raw and b"expires:1900000000" not in raw and b"tok123" not in raw
    loaded = store.load("uoh")
    assert loaded.cookie("JSESSIONID") == "j1"
    assert oct((settings.sessions_dir / "uoh.enc").stat().st_mode & 0o777) == "0o600"


def test_missing_session(store):
    with pytest.raises(SessionMissing):
        store.load("uoh")


def test_identity_mismatch_rejected(store, record):
    store.save(record)
    other = make_record(user_id="_99_1")
    with pytest.raises(IdentityMismatch):
        store.save(other, expect_identity=record.identity_hash)


def test_delete_then_missing(store, record):
    store.save(record)
    assert store.delete("uoh")
    with pytest.raises(SessionMissing):
        store.load("uoh")


def test_filter_cookies_keeps_only_university_host():
    cookies = [
        {"name": "BbRouter", "value": "x", "domain": "uoh.blackboard.com"},
        {"name": "ESTSAUTH", "value": "ms", "domain": ".login.microsoftonline.com"},
        {"name": "wide", "value": "w", "domain": ".blackboard.com"},
        {"name": "edu", "value": "e", "domain": ".edu.sa"},
    ]
    kept = filter_cookies(cookies, "uoh.blackboard.com")
    assert [c["name"] for c in kept] == ["BbRouter"]


def test_parse_bbrouter_and_public_view(record):
    assert parse_bbrouter(record.cookie("BbRouter"))["timeout"] == "10800"
    assert record.xsrf_token() == "tok123"
    view = record.public_view()
    assert "tok123" not in json.dumps(view) and "j1" not in json.dumps(view)
    assert view["blackboard_session_hint"] == {"expires": "1900000000", "timeout": "10800"}


def test_event_log_has_no_secrets(store, settings):
    store.log_event("uoh", "minted", cookies=["secret"], value="secret", xsrf="secret", timeout="10800")
    text = settings.session_log.read_text()
    assert "secret" not in text and "10800" in text


def test_login_lock_check_never_signals_on_windows(settings, monkeypatch):
    import os

    from ostathly.session import login_helper
    from ostathly.universities import resolve

    uni = resolve("uoh")
    lock = login_helper._lock_path(settings, uni)
    lock.write_text("999999")
    monkeypatch.setattr(login_helper.sys, "platform", "win32")
    monkeypatch.setattr(login_helper.os, "kill", lambda *a: pytest.fail("os.kill terminates the process on Windows"))
    assert login_helper.login_in_progress(settings, uni)
    old = lock.stat().st_mtime - login_helper.LOGIN_LOCK_MAX_AGE_S - 1
    os.utime(lock, (old, old))
    assert not login_helper.login_in_progress(settings, uni) and not lock.exists()
