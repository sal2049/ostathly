"""End-to-end login helper test against a fake Blackboard (headless; needs a Chromium build)."""

from __future__ import annotations

import asyncio
import os
import shutil
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from ostathly.session import login_helper
from ostathly.universities import University

BROWSER = os.environ.get("OSTATHLY_BROWSER_PATH") or (
    "/opt/pw-browsers/chromium" if os.path.exists("/opt/pw-browsers") else None
)


def _find_chromium() -> str | None:
    if BROWSER and os.path.isfile(BROWSER):
        return BROWSER
    if BROWSER and os.path.isdir(BROWSER):
        for root, _dirs, files in os.walk(BROWSER):
            for name in ("chrome", "chromium", "headless_shell"):
                if name in files:
                    return os.path.join(root, name)
    found = shutil.which("chromium") or shutil.which("google-chrome")
    if found:
        return found
    try:  # Playwright's own Chromium (CI installs it with `playwright install chromium`)
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            path = p.chromium.executable_path
        return path if os.path.exists(path) else None
    except Exception:
        return None


CHROMIUM = _find_chromium()
pytestmark = pytest.mark.skipif(CHROMIUM is None, reason="no Chromium available")


class FakeBlackboard(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        cookies = self.headers.get("Cookie", "")
        if self.path.startswith("/learn/api/public/v1/users/me"):
            if "BbRouter=" in cookies:
                body = b'{"id":"_42_1","userName":"s1","name":{"given":"Test","family":"Student"}}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(401)
                self.end_headers()
            return
        # Visiting the site "logs in" (like an SSO that remembers the device).
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Set-Cookie", "BbRouter=expires:1900000000,timeout:10800,xsrf:abc; Path=/; HttpOnly")
        self.send_header("Set-Cookie", "JSESSIONID=js; Path=/")
        self.end_headers()
        self.wfile.write(b"<html><body>Blackboard <form><input id=user_id><input id=password type=password></form></body></html>")


@pytest.fixture
def fake_bb():
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    server = ThreadingHTTPServer(("127.0.0.1", port), FakeBlackboard)
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{port}"
    server.shutdown()


async def test_login_consent_and_silent_refresh(fake_bb, settings, store, monkeypatch):
    monkeypatch.setenv("OSTATHLY_BROWSER_PATH", CHROMIUM)
    real_launch = login_helper._launch

    async def headless_launch(profile_dir, headless):
        return await real_launch(profile_dir, True)

    monkeypatch.setattr(login_helper, "_launch", headless_launch)
    monkeypatch.setattr(
        login_helper,
        "_consent_html",
        lambda u, names: "<html><body><ul>" + "".join(f"<li>{n}</li>" for n in names) + "</ul><script>window.__ostathlyChoice='allow'</script></body></html>",
    )
    uni = University(
        id="fake", short="FAKE", name_en="Fake U", name_ar="", type="public", base_url=fake_bb, methods=("native",)
    )
    record = await asyncio.wait_for(login_helper.interactive_login(uni, settings, store, timeout_s=30, log=lambda *_: None), 60)
    assert record.display_name == "Test Student"
    assert sorted(c["name"] for c in record.cookies) == ["BbRouter", "JSESSIONID"]
    assert store.load("fake").xsrf_token() == "abc"
    import json

    prefs = json.loads((settings.profiles_dir / "fake" / "Default" / "Preferences").read_text())
    assert prefs.get("credentials_enable_service") is False
    assert prefs["profile"]["password_manager_enabled"] is False
    events = [e["event"] for e in store.read_events("fake")]
    assert "minted" in events

    refreshed = await asyncio.wait_for(login_helper.silent_refresh(uni, settings, store), 60)
    assert refreshed is not None and refreshed.identity_hash == record.identity_hash


async def test_consent_declined_saves_nothing(fake_bb, settings, store, monkeypatch):
    monkeypatch.setenv("OSTATHLY_BROWSER_PATH", CHROMIUM)
    real_launch = login_helper._launch

    async def headless_launch(profile_dir, headless):
        return await real_launch(profile_dir, True)

    monkeypatch.setattr(login_helper, "_launch", headless_launch)
    monkeypatch.setattr(login_helper, "_consent_html", lambda u, n: "<script>window.__ostathlyChoice='deny'</script>")
    uni = University(id="fake2", short="F2", name_en="F2", name_ar="", type="public", base_url=fake_bb)
    with pytest.raises(Exception):
        await asyncio.wait_for(login_helper.interactive_login(uni, settings, store, timeout_s=30, log=lambda *_: None), 60)
    assert not store.exists("fake2")
