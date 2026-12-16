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
    from ..ui import fonts_css, university_logo_data_uri

    uni_label = html.escape(university.name_ar or university.name_en)
    host_label = html.escape(university.host)
    short_label = html.escape(university.short or university.id.upper())
    logo_uri = university_logo_data_uri(university.id)
    if logo_uri:
        uni_mark = f'<span class="uni-logo" title="{uni_label}"><img src="{logo_uri}" alt="{short_label}"></span>'
    else:
        uni_mark = f'<span class="uni-fallback">{short_label}</span>'

    cookie_chips = "".join(f"<code>{html.escape(n)}</code>" for n in cookie_names)
    cookie_count = len(cookie_names)
    check_svg = (
        '<svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" '
        'stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="12" cy="12" r="9.5"/><path d="m8.5 12.2 2.3 2.3 4.8-5"/></svg>'
    )
    lock_svg = (
        '<svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7.5a4 4 0 0 1 8 0V11"/></svg>'
    )
    chev_svg = (
        '<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg>'
    )

    return f"""<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>أستاذلي · ربط الحساب</title>
<style>
{fonts_css()}
:root{{
  --bg:#09090b;--card:#151517;--rec:#0d0d0f;--fg:#f5f5f7;--fg-soft:#d4d4d8;--muted:#8e8e93;
  --line:rgba(255,255,255,.085);--line-soft:rgba(255,255,255,.05);
  --blush:#ffd3c7;--blush-fg:#1a1412;--ok:#34c77b;--ok-bg:rgba(52,199,123,.13);
  --cta:#2471bc;--cta-h:#2d80d1;--ghost:rgba(255,255,255,.05);--ghost-h:rgba(255,255,255,.09);
  --logo-filter:brightness(0) invert(1);--logo-opacity:.96;
}}
@media (prefers-color-scheme:light){{:root{{
  --bg:#f4f4f5;--card:#ffffff;--rec:#f4f4f5;--fg:#111113;--fg-soft:#2c2c30;--muted:#6e6e73;
  --line:rgba(0,0,0,.09);--line-soft:rgba(0,0,0,.055);
  --blush:#ffe0d6;--blush-fg:#2b1510;--ok:#0e9f6e;--ok-bg:rgba(14,159,110,.11);
  --cta:#1d6eb8;--cta-h:#175b9a;--ghost:rgba(0,0,0,.04);--ghost-h:rgba(0,0,0,.08);
  --logo-filter:brightness(0);--logo-opacity:.86;
}}}}
*{{box-sizing:border-box;margin:0;padding:0}}
body{{
  min-height:100vh;display:flex;align-items:center;justify-content:center;padding:28px 16px;
  background:var(--bg);color:var(--fg);
  font:400 14px/1.6 "Thmanyah Sans",-apple-system,BlinkMacSystemFont,"SF Pro Arabic","Noto Sans Arabic",system-ui,sans-serif;
  -webkit-font-smoothing:antialiased;
}}
.card{{
  width:100%;max-width:468px;background:var(--card);border:1px solid var(--line);
  border-radius:24px;padding:24px;display:flex;flex-direction:column;gap:18px;
  box-shadow:0 20px 50px -24px rgba(0,0,0,.65);
}}
.head{{display:flex;align-items:center;justify-content:space-between;gap:14px}}
.uni-logo{{display:inline-flex;align-items:center;background:transparent;border:0;padding:0;flex-shrink:0}}
.uni-logo img{{display:block;height:36px;width:auto;max-width:150px;object-fit:contain;filter:var(--logo-filter);opacity:var(--logo-opacity)}}
.uni-fallback{{display:inline-flex;align-items:center;height:34px;padding:0 10px;border-radius:10px;background:var(--rec);border:1px solid var(--line);font-size:12px;font-weight:700}}
.hero{{display:flex;flex-direction:column;gap:4px}}
.kicker{{font-size:12.5px;color:var(--muted);line-height:1.35}}
.title{{font-size:21px;font-weight:700;line-height:1.3;color:var(--fg)}}
.pill{{
  display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:600;
  padding:5px 12px;border-radius:999px;background:var(--blush);color:var(--blush-fg);white-space:nowrap;flex-shrink:0;
}}
.sub-line{{font-size:13.5px;color:var(--fg-soft);line-height:1.55;margin-top:2px}}
.host-chip{{display:inline-block;direction:ltr;unicode-bidi:isolate;font-family:ui-monospace,"SF Mono",Menlo,monospace;font-size:12px;color:var(--muted)}}
.rec{{
  background:var(--rec);border:1px solid var(--line-soft);border-radius:16px;padding:15px 16px;
  display:flex;flex-direction:column;gap:11px;
}}
.item{{display:flex;align-items:flex-start;gap:10px;font-size:13.5px;color:var(--fg);line-height:1.48}}
.item svg{{color:var(--ok);flex-shrink:0;margin-top:3px}}
.item small{{display:block;font-size:12px;color:var(--muted);margin-top:1px}}
details{{border-top:1px solid var(--line-soft);padding-top:10px;margin-top:2px}}
summary{{
  list-style:none;cursor:pointer;font-size:12px;font-weight:500;color:var(--muted);
  display:inline-flex;align-items:center;gap:6px;user-select:none;
}}
summary::-webkit-details-marker{{display:none}}
summary svg{{transition:transform 150ms ease}}
details[open] summary svg{{transform:rotate(180deg)}}
summary:hover{{color:var(--fg)}}
.chips{{display:flex;flex-wrap:wrap;gap:6px;margin-top:9px;direction:ltr;justify-content:flex-end}}
.chips code{{
  font-family:ui-monospace,"SF Mono",Menlo,monospace;font-size:11px;
  padding:3px 8px;border-radius:7px;background:var(--card);border:1px solid var(--line-soft);color:var(--muted);
}}
.actions{{display:flex;flex-direction:column;gap:8px}}
button{{
  width:100%;font-family:inherit;border-radius:14px;cursor:pointer;transition:background 150ms ease,transform 100ms ease;
}}
button:active{{transform:translateY(1px)}}
#allow{{
  min-height:48px;border:0;background:var(--cta);color:#fff;font-size:14.5px;font-weight:700;padding:12px 18px;
}}
#allow:hover{{background:var(--cta-h)}}
#cancel{{
  min-height:42px;border:1px solid var(--line);background:var(--ghost);color:var(--muted);font-size:13.5px;font-weight:500;padding:10px 16px;
}}
#cancel:hover{{background:var(--ghost-h);color:var(--fg)}}
.foot{{
  display:flex;align-items:center;justify-content:center;gap:7px;
  font-size:12px;color:var(--muted);text-align:center;line-height:1.5;
}}
.foot svg{{opacity:.72;flex-shrink:0}}
.done-box{{display:flex;flex-direction:column;align-items:center;text-align:center;gap:10px;padding:14px 6px}}
.done-icon{{width:44px;height:44px;border-radius:14px;background:var(--ok-bg);color:var(--ok);display:inline-flex;align-items:center;justify-content:center}}
.done-icon.muted{{background:var(--rec);color:var(--muted)}}
</style></head>
<body>
<div class="card" id="card">
  <div class="head">
    {uni_mark}
    <span class="pill">آمن ومحلي</span>
  </div>

  <div class="hero">
    <div class="kicker">جاهز للربط مع أستاذلي</div>
    <h2 class="title">تم تسجيل دخولك بنجاح</h2>
    <p class="sub-line">
      تأكيد أخير لربط حسابك في <strong>{uni_label}</strong> (<span class="host-chip">{host_label}</span>) مع مساعدك الذكي على هذا الجهاز.
    </p>
  </div>

  <div class="rec">
    <div class="item">
      {check_svg}
      <div><strong>جلسة مشفّرة على جهازك فقط</strong><small>مفتاح التشفير محفوظ في سلسلة مفاتيح نظامك ولا يغادر جهازك أبدًا.</small></div>
    </div>
    <div class="item">
      {check_svg}
      <div><strong>كلمة مرورك تبقى لك</strong><small>أستاذلي لا يرى أو يحفظ كلمة المرور في أي وقت.</small></div>
    </div>
    <div class="item">
      {check_svg}
      <div><strong>تحكم كامل بيدك</strong><small>قراءة المقررات والمواعيد والدرجات، ولا يُسلَّم أي واجب بدون ضغطة منك.</small></div>
    </div>
    <details>
      <summary>{chev_svg}<span>التفاصيل التقنية (الجلسة المحفوظة: {cookie_count})</span></summary>
      <div class="chips">{cookie_chips}</div>
    </details>
  </div>

  <div class="actions">
    <button id="allow" type="button">متابعة وربط الحساب</button>
    <button id="cancel" type="button">إلغاء</button>
  </div>

  <p class="foot">{lock_svg}<span>يمكنك فصل الحساب في أي وقت عبر <span class="host-chip">ostathly logout</span></span></p>
</div>
<script>
const card = document.getElementById("card");
document.getElementById("allow").addEventListener("click", () => {{
  window.__ostathlyChoice = "allow";
  card.innerHTML = '<div class="done-box"><span class="done-icon">{check_svg}</span><h2 class="title">تم ربط حسابك بنجاح</h2><p class="sub-line">يمكنك إغلاق هذه النافذة الآن والعودة إلى مساعدك الذكي.</p></div>';
}});
document.getElementById("cancel").addEventListener("click", () => {{
  window.__ostathlyChoice = "deny";
  card.innerHTML = '<div class="done-box"><span class="done-icon muted">{lock_svg}</span><h2 class="title">تم الإلغاء</h2><p class="sub-line">لم يتم حفظ أي بيانات على جهازك. يمكنك إغلاق هذه النافذة.</p></div>';
}});
</script>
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


# Chrome aborts a load when macOS reports a network change (e.g. an IPv6 address rotating); the page is fine on retry.
NETWORK_BLIPS = ("ERR_NETWORK_CHANGED", "ERR_NETWORK_IO_SUSPENDED")


async def _goto_steady(page, url: str, *, tries: int = 3, **kwargs):
    for attempt in range(tries):
        try:
            return await page.goto(url, **kwargs)
        except Exception as exc:
            if attempt == tries - 1 or not any(code in str(exc) for code in NETWORK_BLIPS):
                raise
            await asyncio.sleep(1)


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
        try:
            # domcontentloaded: the form is usable long before every image and script on the page has loaded.
            await _goto_steady(page, university.login_url, wait_until="domcontentloaded")
        except Exception as exc:
            raise OstathlyError(f"Could not open {university.host}. Check your internet connection and try again.", detail=str(exc)[:200])
        log(f"A browser window opened on {university.host}. Log in there the way you normally do.")
        me = None
        active_page = page
        dropped = False
        deadline = asyncio.get_running_loop().time() + timeout_s
        while asyncio.get_running_loop().time() < deadline:
            if not ctx.pages or all(p.is_closed() for p in ctx.pages):
                raise OstathlyError("Login window was closed before login finished.")
            active_page = next((p for p in ctx.pages if not p.is_closed()), page)
            if active_page.url.startswith("chrome-error://"):
                # A step of the sign-in (often the form POST) was dropped. Reloading would re-send the form, so
                # start over with a plain GET: it lands in Blackboard if the sign-in went through, else on the login page.
                if not dropped:
                    log("The connection dropped during sign-in; reopening Blackboard…")
                dropped = True
                try:
                    await _goto_steady(active_page, university.base_url + "/ultra", wait_until="domcontentloaded")
                except Exception:
                    pass  # still offline: the error page stays and the next round tries again
            me = await _whoami(ctx, university.base_url, active_page)
            if me:
                break
            await asyncio.sleep(1)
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
        try:
            # Timed polling, not the default animation-frame polling, which stalls while the window is hidden.
            await consent_page.wait_for_function("window.__ostathlyChoice !== undefined", polling=250, timeout=timeout_s * 1000)
            choice = await consent_page.evaluate("window.__ostathlyChoice")
        except Exception as exc:
            if consent_page.is_closed():
                raise OstathlyError("The approval window was closed; nothing was saved.")
            raise SessionExpired("The approval was not given in time; nothing was saved.") from exc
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
            await _goto_steady(page, university.base_url + "/ultra", wait_until="networkidle", timeout=45000)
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
