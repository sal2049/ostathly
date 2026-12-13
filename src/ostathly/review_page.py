"""Fallback review page on 127.0.0.1 for clients that cannot render MCP Apps widgets.

The URL (which carries the one-time review token) is opened in the student's browser by this
process directly; it is never returned to the model.

Defence in depth on top of the unguessable token: only 127.0.0.1:<port> is accepted as the Host
(blocks DNS rebinding), a POST must come from the page itself (Origin check), and every response
forbids framing, referrers and outside resources.
"""

from __future__ import annotations

import asyncio
import html
import socket
import webbrowser

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse
from starlette.routing import Route

from .blackboard.submit import SubmissionManager
from .errors import OstathlyError
from .ui import fonts_css, university_logo_data_uri

PAGE = """<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>أستاذلي · راجع قبل الإرسال</title>
<style>
{fonts}
:root{{--bg:#f4f4f5;--card:#ffffff;--rec:#f4f4f5;--fg:#111113;--fg-soft:#2c2c30;--muted:#6e6e73;--line:rgba(0,0,0,.09);--line-soft:rgba(0,0,0,.055);--blush:#ffe0d6;--blush-fg:#2b1510;--ok:#0e9f6e;--warn:#b45309;--cta:#1d6eb8;--cta-h:#175b9a;--cta-off:#9dbbd8;--sw-off:#d4d4d8;--sw-on:#0e9f6e;--logo-filter:brightness(0);--logo-opacity:.86;}}
@media (prefers-color-scheme:dark){{:root{{--bg:#09090b;--card:#151517;--rec:#0d0d0f;--fg:#f5f5f7;--fg-soft:#d4d4d8;--muted:#8e8e93;--line:rgba(255,255,255,.08);--line-soft:rgba(255,255,255,.045);--blush:#ffd3c7;--blush-fg:#1a1412;--ok:#34c77b;--warn:#f5a524;--cta:#2471bc;--cta-h:#2d80d1;--cta-off:#1d4469;--sw-off:#27272b;--sw-on:#34c77b;--logo-filter:brightness(0) invert(1);--logo-opacity:.96;}}}}
*{{box-sizing:border-box}}
body{{margin:0;padding:36px 16px;background:var(--bg);color:var(--fg);font:400 14px/1.6 "Thmanyah Sans",-apple-system,"SF Pro Arabic","SF Pro Text","Noto Sans Arabic",system-ui,sans-serif;-webkit-font-smoothing:antialiased}}
.card{{max-width:520px;margin:0 auto;background:var(--card);border:1px solid var(--line);border-radius:22px;padding:20px;display:flex;flex-direction:column;gap:16px;box-shadow:0 12px 34px -18px rgba(0,0,0,.45)}}
.head{{display:flex;justify-content:space-between;align-items:center;gap:12px}}
.identity{{display:flex;align-items:center;gap:12px;min-width:0}}
.uni-logo{{display:inline-flex;align-items:center;background:transparent;border:0;padding:0;flex-shrink:0}}
.uni-logo img{{display:block;height:36px;width:auto;max-width:108px;object-fit:contain;filter:var(--logo-filter);opacity:var(--logo-opacity)}}
.uni-fallback{{display:inline-flex;align-items:center;height:34px;padding:0 10px;border-radius:10px;background:var(--rec);border:1px solid var(--line);font-size:11.5px;font-weight:700}}
.kicker{{font-size:12.5px;color:var(--muted);line-height:1.3}}
.title{{font-size:18px;font-weight:700;margin:0;line-height:1.32}}
.pill{{display:inline-flex;align-items:center;gap:5px;font-size:12px;font-weight:600;padding:5px 11px;border-radius:999px;background:var(--blush);color:var(--blush-fg);white-space:nowrap}}
.rec{{background:var(--rec);border:1px solid var(--line-soft);border-radius:16px;padding:14px 16px}}
.fname{{font-weight:700;font-size:14.5px;word-break:break-word;unicode-bidi:plaintext}}
.fmeta{{font-size:12px;color:var(--muted);margin-top:2px}}
details{{margin-top:10px;padding-top:9px;border-top:1px solid var(--line-soft);font-size:11.5px;color:var(--muted)}}
details code{{display:block;margin-top:4px;font-family:ui-monospace,Menlo,monospace;font-size:11px;word-break:break-all;color:var(--fg-soft);direction:ltr;text-align:left}}
.grid{{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px 14px;padding:0 4px;font-size:13px;font-weight:500}}
.chk{{display:flex;align-items:center;gap:7px}} .chk.warn{{color:var(--warn)}}
.dot{{width:8px;height:8px;border-radius:999px;background:var(--ok);flex-shrink:0}} .chk.warn .dot{{background:var(--warn)}}
.changes{{background:var(--rec);border:1px solid var(--line-soft);border-radius:15px;padding:12px 15px}}
.changes h4{{margin:0 0 8px;font-size:12.5px;font-weight:700}}
.changes ul{{margin:0;padding:0 16px 0 0;font-size:12.5px;color:var(--fg-soft);display:flex;flex-direction:column;gap:4px}}
.gate{{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:13px 16px;border:1px solid var(--line-soft);border-radius:16px;cursor:pointer;background:var(--rec);font-size:14.5px;font-weight:700;margin-bottom:14px}}
.gate input{{width:18px;height:18px;accent-color:var(--sw-on)}}
button{{width:100%;min-height:48px;font:700 14.5px/1.2 "Thmanyah Sans",system-ui,sans-serif;padding:12px 18px;border-radius:14px;background:var(--cta);color:#fff;border:0;cursor:pointer;transition:background .15s}}
button:hover:not(:disabled){{background:var(--cta-h)}} button:disabled{{background:var(--cta-off);color:rgba(255,255,255,.5);cursor:not-allowed}}
.foot{{margin:0;font-size:12px;color:var(--muted);text-align:center}}
</style></head><body><div class="card">
<div class="head"><div class="identity">{uni_badge}<div><div class="kicker">راجع قبل الإرسال</div><h2 class="title" dir="auto">{title}</h2></div></div><span class="pill">مهلة 5 دقائق</span></div>
<div class="rec"><div class="fname" dir="auto">{fname}</div><div class="fmeta" dir="auto">{kb} KB · {course}</div>
<details><summary>التحقق من الملف (المسار و SHA-256)</summary><code>{path}</code><code>sha256: {sha}</code></details></div>
<div class="grid"><div class="chk"><span class="dot"></span><span>الموعد: {due}</span></div><div class="chk {warn_cls}"><span class="dot"></span><span>المحاولات المتبقية: {left}</span></div></div>
{changes_block}
<form method="post" action="/review/{token}">
<label class="gate"><span>فتحت الملف وراجعته</span><input type="checkbox" name="reviewed" value="yes" onchange="document.getElementById('b').disabled=!this.checked"></label>
<button id="b" disabled>إرسال إلى Blackboard</button></form>
<p class="foot">موافقتك لهذا الملف بالذات ولمرة واحدة، وتنتهي خلال 5 دقائق. المساعد لا يستطيع الضغط على هذا الزر.</p>
</div></body></html>"""


class ReviewPage:
    def __init__(self, submissions: SubmissionManager) -> None:
        self.submissions = submissions
        self.port: int | None = None
        self._task: asyncio.Task | None = None
        self._server = None

    def _origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def _refuse(self, request: Request, *, post: bool) -> PlainTextResponse | None:
        if request.headers.get("host") != f"127.0.0.1:{self.port}":
            return PlainTextResponse("Wrong host.", status_code=421)
        if post and request.headers.get("origin") not in (self._origin(), None):
            return PlainTextResponse("Cross-site request refused.", status_code=403)
        if post and request.headers.get("sec-fetch-site") not in (None, "same-origin", "none"):
            return PlainTextResponse("Cross-site request refused.", status_code=403)
        return None

    async def _get(self, request: Request):
        if (bad := self._refuse(request, post=False)) is not None:
            return bad
        token = request.path_params["token"]
        try:
            r = self.submissions.get(token)
        except OstathlyError as exc:
            return HTMLResponse(f"<p>{html.escape(exc.message)}</p>", status_code=410)
        p = r.public()
        e = html.escape
        logo_uri = university_logo_data_uri(r.university_id)
        uni_title = e(" · ".join(x for x in (p.get("university_name_ar"), p.get("university_name_en")) if x) or p.get("university_short") or r.university_id)
        if logo_uri:
            uni_badge = f'<span class="uni-logo" title="{uni_title}"><img src="{logo_uri}" alt="{e(p.get("university_short") or r.university_id)}"></span>'
        else:
            uni_badge = f'<span class="uni-fallback" title="{uni_title}">{e(p.get("university_short") or r.university_id.upper())}</span>'
        changes = p.get("changes_applied") or []
        if changes:
            items_html = "".join(f'<li dir="auto">{e(str(c))}</li>' for c in changes)
            changes_block = f'<div class="changes"><h4>التعديلات المطبّقة على الملف</h4><ul>{items_html}</ul></div>'
        else:
            changes_block = ""
        return HTMLResponse(
            PAGE.format(
                fonts=fonts_css(),
                uni_badge=uni_badge,
                title=e(p["assignment_title"]),
                course=e(p["course_name"]),
                due=e(p["due_riyadh"] or "بدون موعد"),
                left="غير محدودة" if p["attempts_left"] is None else p["attempts_left"],
                warn_cls="warn" if p["attempts_left"] == 1 else "",
                fname=e(r.filename),
                kb=round(r.size / 1024),
                path=e(r.file_path),
                sha=r.sha256,
                changes_block=changes_block,
                token=e(token),
            )
        )

    async def _post(self, request: Request):
        if (bad := self._refuse(request, post=True)) is not None:
            return bad
        token = request.path_params["token"]
        form = await request.form()
        try:
            out = await self.submissions.approve(token, reviewed_confirmed=form.get("reviewed") == "yes")
        except OstathlyError as exc:
            detail = " · ".join(
                p
                for p in (
                    f"HTTP {exc.extra['status']}" if exc.extra.get("status") else "",
                    str(exc.extra.get("blackboard_message") or ""),
                )
                if p
            )
            extra = f"<p><small>{html.escape(detail)}</small></p>" if detail else ""
            return HTMLResponse(f"<h3>لم يتم التسليم</h3><p>{html.escape(exc.message)}</p>{extra}", status_code=400)
        receipt_part = f" · receipt {html.escape(str(out['receipt_id']))}" if out.get("receipt_id") else ""
        return HTMLResponse(
            f"<h3>✔ تم الإرسال إلى Blackboard</h3><p>Attempt {html.escape(str(out.get('attempt_id')))} · status "
            f"{html.escape(str(out.get('status')))}{receipt_part}</p><p>يمكنك إغلاق هذه الصفحة الآن.</p>"
        )

    def build_app(self) -> Starlette:
        app = Starlette(routes=[Route("/review/{token}", self._get, methods=["GET"]), Route("/review/{token}", self._post, methods=["POST"])])
        app.add_middleware(_SecurityHeaders)
        return app

    async def ensure_running(self) -> int:
        if self.port:
            return self.port
        import uvicorn

        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        self.port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(self.build_app(), log_level="error", access_log=False))
        self._server = server
        self._task = asyncio.create_task(server.serve(sockets=[sock]))
        await asyncio.sleep(0.2)
        return self.port

    async def aclose(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except BaseException:
                pass
        self._task = None
        self._server = None

    async def open(self, token: str) -> None:
        port = await self.ensure_running()
        webbrowser.open(f"http://127.0.0.1:{port}/review/{token}")


class _SecurityHeaders:
    """No framing, no referrer (the URL carries the token), no outside resources, no caching."""

    HEADERS = [
        (b"content-security-policy", b"default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; font-src data:; img-src data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"),
        (b"x-frame-options", b"DENY"),
        (b"referrer-policy", b"no-referrer"),
        (b"cache-control", b"no-store"),
        (b"x-content-type-options", b"nosniff"),
    ]

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                message.setdefault("headers", [])
                message["headers"] = list(message["headers"]) + self.HEADERS
            await send(message)

        await self.app(scope, receive, send_with_headers)
