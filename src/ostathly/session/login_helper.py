"""Login helper: the student logs in on the university's own page in a real browser.

The helper never reads, fills or records any form field or request body. It only:
  1. opens the university's login page in a persistent browser profile on this machine,
  2. waits until Blackboard's `users/me` answers 200 (login finished, whatever method was used),
  3. shows a consent page listing the cookie names it will keep (for the Blackboard host only),
  4. saves those cookies encrypted.

The persistent profile is what makes re-login fast ("remember this device", SSO cookies).
"""

from __future__ import annotations

import asyncio
import html
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from ..config import Settings
from ..errors import OstathlyError, SessionExpired
from ..timeutil import now_utc, to_iso
from ..universities import University
from .store import SessionRecord, SessionStore, filter_cookies, identity_hash

ME_PATH = "/learn/api/public/v1/users/me"
PRIVATE_ME_PATH = "/learn/api/v1/users/me"
LOGIN_LOCK_MAX_AGE_S = 15 * 60  # longer than the default 10-minute login window


def _disable_password_saving(profile_dir: Path) -> None:
    """Turn off the browser's own password saving inside our profile (we never want a copy here)."""
    prefs_path = profile_dir / "Default" / "Preferences"
    prefs_path.parent.mkdir(parents=True, exist_ok=True)
    prefs: dict[str, Any] = {}
    if prefs_path.exists():
        try:
            prefs = json.loads(prefs_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            prefs = {}
    prefs["credentials_enable_service"] = False
    prefs.setdefault("profile", {})["password_manager_enabled"] = False
    prefs_path.write_text(json.dumps(prefs), encoding="utf-8")


async def _launch(profile_dir: Path, headless: bool):
    from playwright.async_api import async_playwright

    pw = await async_playwright().start()
    kwargs: dict[str, Any] = dict(user_data_dir=str(profile_dir), headless=headless, viewport={"width": 1100, "height": 800})
    if os.environ.get("OSTATHLY_BROWSER_PATH"):
        kwargs["executable_path"] = os.environ["OSTATHLY_BROWSER_PATH"]
    last_exc: Exception | None = None
    channels = (None,) if "executable_path" in kwargs else ("chrome", "msedge", None)
    for channel in channels:  # prefer the installed browser (OS keychain-backed storage)
        try:
            ctx = await pw.chromium.launch_persistent_context(channel=channel, **kwargs) if channel else (
                await pw.chromium.launch_persistent_context(**kwargs)
            )
            return pw, ctx
        except Exception as exc:  # channel not installed
            last_exc = exc
    await pw.stop()
    raise OstathlyError(
        "Could not start a browser. Install Google Chrome, or run `playwright install chromium`.",
        detail=str(last_exc)[:200],
    )


async def _whoami(ctx, base_url: str, page=None) -> dict[str, Any] | None:
    # Prefer in-page fetch when on the university's own origin (same TLS/WAF fingerprint as the live tab).
    if page is not None and not page.is_closed():
        try:
            origin = base_url.rstrip("/")
            if page.url.startswith(origin + "/") or page.url == origin:
                data = await page.evaluate(
                    """async (paths) => {
                        for (const p of paths) {
                            try {
                                const r = await fetch(p, { credentials: "same-origin", redirect: "error", cache: "no-store", headers: { Accept: "application/json" } });
                                if (r.status === 200 && (r.headers.get("content-type") || "").includes("json")) {
                                    const body = await r.json();
                                    if (body && body.id) return body;
                                }
                            } catch {}
                        }
                        return null;
                    }""",
                    [ME_PATH, PRIVATE_ME_PATH],
                )
                if isinstance(data, dict) and data.get("id"):
                    return data
        except Exception:
            pass
    for path in (ME_PATH, PRIVATE_ME_PATH):
        try:
            resp = await ctx.request.get(base_url + path, headers={"Accept": "application/json"}, max_redirects=0, timeout=15000)
        except Exception:
            continue
        if resp.status == 200 and "json" in (resp.headers.get("content-type") or ""):
            try:
                data = await resp.json()
            except Exception:
                continue
            if isinstance(data, dict) and data.get("id"):
                return data
    return None


def _consent_html(university: University, cookie_names: list[str]) -> str:
    names = "".join(f"<li><code>{html.escape(n)}</code></li>" for n in cookie_names)
    return f"""<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<title>Ostathly – consent</title>
<style>body{{font-family:-apple-system,system-ui,sans-serif;max-width:640px;margin:40px auto;padding:0 16px;line-height:1.6}}
.en{{direction:ltr;text-align:left;color:#444}} button{{font-size:16px;padding:10px 18px;margin:8px;border-radius:8px;border:1px solid #888;cursor:pointer}}
#allow{{background:#1f5fbf;color:#fff;border-color:#1f5fbf}} code{{background:#f2f2f2;padding:1px 5px;border-radius:4px}}</style></head>
<body>
<h2>أستاذلي – موافقة على حفظ الجلسة</h2>
<p>سجّلت الدخول بنجاح إلى بلاك بورد <b>{html.escape(university.name_ar or university.name_en)}</b>.
سيحفظ أستاذلي <b>ملفات تعريف الارتباط الخاصة بـ {html.escape(university.host)} فقط</b>، مشفّرة على جهازك، ليتمكن من قراءة مقرراتك.
لا نرى كلمة المرور ولا نحفظها.</p>
<div class="en"><p>You are logged in to Blackboard at <b>{html.escape(university.host)}</b>. Ostathly will keep
<b>only the cookies for this host</b>, encrypted on this computer, so it can read your courses. Your password is never seen or stored.
These cookies let Ostathly act as you on Blackboard until they expire or you disconnect.</p>
<p>Cookies:</p><ul>{names}</ul></div>
<button id="allow" onclick="window.__ostathlyChoice='allow';document.body.innerHTML='<h3>✔ تم – Done. You can close this window.</h3>'">موافق / Allow</button>
<button onclick="window.__ostathlyChoice='deny';document.body.innerHTML='<h3>Cancelled.</h3>'">إلغاء / Cancel</button>
</body></html>"""


def _build_record(university: University, me: dict[str, Any], cookies: list[dict], user_agent: str) -> SessionRecord:
    name = me.get("name") or {}
    display = " ".join(x for x in (name.get("given"), name.get("family")) if x) or me.get("userName", "")
    now = to_iso(now_utc())
    return SessionRecord(
        university_id=university.id,
        base_url=university.base_url,
        host=university.host,
        cookies=cookies,
        user_agent=user_agent,
        bb_user_id=str(me["id"]),
        display_name=display,
        identity_hash=identity_hash(str(me["id"]), university.base_url),
        minted_at=now,
        last_verified_at=now,
    )


def _lock_path(settings: Settings, university: University) -> Path:
    return settings.home / f"login-{university.id}.lock"


def login_in_progress(settings: Settings, university: University) -> bool:
    lock = _lock_path(settings, university)
    if not lock.exists():
        return False
    try:
        pid = int(lock.read_text().strip())
        if sys.platform == "win32":  # os.kill(pid, 0) would terminate the process on Windows
            if time.time() - lock.stat().st_mtime < LOGIN_LOCK_MAX_AGE_S:
                return True
            raise OSError("stale lock")
        os.kill(pid, 0)
        return True
    except (ValueError, OSError):
        lock.unlink(missing_ok=True)
        return False


async def interactive_login(
    university: University,
    settings: Settings,
    store: SessionStore,
    *,
    timeout_s: int = 600,
    log=print,
) -> SessionRecord:
    settings.ensure_dirs()
    profile_dir = settings.profiles_dir / university.id
    profile_dir.mkdir(parents=True, exist_ok=True)
    profile_dir.chmod(0o700)
    _disable_password_saving(profile_dir)
    lock = _lock_path(settings, university)
    lock.write_text(str(os.getpid()))
    try:
        pw, ctx = await _launch(profile_dir, headless=False)
    except BaseException:
        # No browser started: drop the lock, or silent_refresh stays blocked while this process lives.
        lock.unlink(missing_ok=True)
        raise
    try:
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        await page.goto(university.login_url)
        log(f"A browser window opened on {university.host}. Log in there the way you normally do.")
        me = None
        active_page = page
        deadline = asyncio.get_running_loop().time() + timeout_s
        while asyncio.get_running_loop().time() < deadline:
            if not ctx.pages or all(p.is_closed() for p in ctx.pages):
                raise OstathlyError("Login window was closed before login finished.")
            active_page = next((p for p in ctx.pages if not p.is_closed()), page)
            me = await _whoami(ctx, university.base_url, active_page)
            if me:
                break
            await asyncio.sleep(2)
        if not me:
            raise SessionExpired("Login was not completed in time.")
        cookies = filter_cookies(await ctx.cookies(university.base_url), university.host)
        if not cookies:
            raise OstathlyError("Logged in, but no Blackboard cookies were found for this host.")
        user_agent = await active_page.evaluate("navigator.userAgent")
        names = sorted({c["name"] for c in cookies})
        consent_page = await ctx.new_page()
        await consent_page.set_content(_consent_html(university, names))
        await consent_page.bring_to_front()
        await consent_page.wait_for_function("window.__ostathlyChoice !== undefined", timeout=timeout_s * 1000)
        choice = await consent_page.evaluate("window.__ostathlyChoice")
        if choice != "allow":
            raise OstathlyError("Consent was declined; nothing was saved.")
        record = _build_record(university, me, cookies, user_agent)
        expected = None
        if store.exists(university.id):
            try:
                expected = store.load(university.id).identity_hash
            except OstathlyError:
                expected = None
        store.save(record, expect_identity=expected)
        store.log_event(university.id, "minted", method="interactive", cookie_names=names, **record.bbrouter_info())
        return record
    finally:
        lock.unlink(missing_ok=True)
        await ctx.close()
        await pw.stop()


async def silent_refresh(university: University, settings: Settings, store: SessionStore) -> SessionRecord | None:
    """Headless re-mint from the persistent profile. Never types anything; works only while SSO/IdP cookies live."""
    profile_dir = settings.profiles_dir / university.id
    if not profile_dir.exists() or login_in_progress(settings, university):
        return None
    try:
        pw, ctx = await _launch(profile_dir, headless=True)
    except OstathlyError:
        return None
    try:
        page = ctx.pages[0] if ctx.pages else await ctx.new_page()
        try:
            await page.goto(university.base_url + "/ultra", wait_until="networkidle", timeout=45000)
        except Exception:
            pass
        me = await _whoami(ctx, university.base_url, page)
        if not me:
            store.log_event(university.id, "silent_refresh_failed")
            return None
        cookies = filter_cookies(await ctx.cookies(university.base_url), university.host)
        record = _build_record(university, me, cookies, await page.evaluate("navigator.userAgent"))
        previous = store.load(university.id) if store.exists(university.id) else None
        store.save(record, expect_identity=previous.identity_hash if previous else None)
        store.log_event(university.id, "refreshed", method="silent", **record.bbrouter_info())
        return record
    except OstathlyError:
        return None
    finally:
        await ctx.close()
        await pw.stop()


def spawn_detached_login(university: University) -> int:
    """Start `ostathly login <id>` as its own process so an MCP tool call can return immediately."""
    import subprocess

    ref = university.base_url if university.type == "unknown" else university.id
    cmd = [sys.executable, "-m", "ostathly.cli", "login", ref]
    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return proc.pid
