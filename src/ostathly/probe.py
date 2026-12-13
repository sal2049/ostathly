"""`ostathly probe`: a sanitized report of how this university's Blackboard answers a cookie session.

The report contains ONLY: endpoint templates (ids replaced by <id>), HTTP status codes, JSON key
names, a short list of enum-like values (content handler ids, gradebook category titles,
availability flags, grading types), counts, and timing. No names, titles, bodies, ids or cookies.
"""

from __future__ import annotations

import time
from typing import Any

from .errors import OstathlyError
from .hub import Connection, Hub

ENUM_KEYS = {
    "contentHandler.id",
    "availability.available",
    "grading.type",
    "status",
    "courseRoleId",
    "ultraStatus",
    "category.title",
    "type",
    "attemptsAllowed",
}


def shape(obj: Any, prefix: str = "", depth: int = 0) -> Any:
    if depth > 6:
        return "…"
    if isinstance(obj, dict):
        return {k: shape(v, f"{prefix}.{k}" if prefix else k, depth + 1) for k, v in obj.items()}
    if isinstance(obj, list):
        return {"_count": len(obj), "_item": shape(obj[0], prefix, depth + 1) if obj else None}
    if prefix in ENUM_KEYS or prefix.endswith(tuple("." + k for k in ENUM_KEYS)):
        return obj if isinstance(obj, (bool, int)) or (isinstance(obj, str) and len(obj) < 60) else type(obj).__name__
    return type(obj).__name__


def _enum_values(items: list[dict], getter) -> list[str]:
    vals = sorted({str(v) for v in (getter(i) for i in items) if v is not None})
    return vals[:40]


async def run_probe(hub: Hub, ref: str | None) -> dict[str, Any]:
    conn: Connection = await hub.connection(ref)
    api = conn.api
    report: dict[str, Any] = {"university": conn.university.id, "checks": []}

    async def check(name: str, template: str, coro):
        t0 = time.monotonic()
        entry: dict[str, Any] = {"name": name, "endpoint": template}
        try:
            data = await coro
            entry["ok"] = True
            entry["shape"] = shape(data)
        except OstathlyError as exc:
            entry["ok"] = False
            entry["error"] = exc.code
            entry["status"] = exc.extra.get("status")
            data = None
        entry["ms"] = int((time.monotonic() - t0) * 1000)
        report["checks"].append(entry)
        return data

    await check("me_public", "/learn/api/public/v1/users/me", api._get("/learn/api/public/v1/users/me", cache=False))
    await check("me_private", "/learn/api/v1/users/me", api._get("/learn/api/v1/users/me", cache=False))
    original_ua = conn.client._client.headers.get("User-Agent")
    conn.client._client.headers["User-Agent"] = "OstathlyProbe/1.0"
    await check("me_other_user_agent", "/learn/api/public/v1/users/me (different UA)", api._get("/learn/api/public/v1/users/me", cache=False))
    conn.client._client.headers["User-Agent"] = original_ua
    report["session_hint"] = conn.record.bbrouter_info()
    report["has_xsrf_in_bbrouter"] = bool(conn.record.xsrf_token())

    members = await check("memberships_public", "/learn/api/public/v1/users/<id>/courses?expand=course", api.memberships()) or []
    report["course_count"] = len(members)
    handler_ids: set[str] = set()
    category_titles: set[str] = set()
    grading_types: set[str] = set()
    column_keys: set[str] = set()
    sample_courses = [m.get("courseId") or (m.get("course") or {}).get("id") for m in members][:3]
    for cid in [c for c in sample_courses if c]:
        tops = await check("contents_top", "/learn/api/public/v1/courses/<id>/contents", api.contents(cid)) or []
        handler_ids.update(_enum_values(tops, lambda i: (i.get("contentHandler") or {}).get("id")))
        for folder in [t for t in tops if (t.get("contentHandler") or {}).get("id") in ("resource/x-bb-folder", "resource/x-bb-lesson")][:3]:
            kids = await check("contents_children", "/learn/api/public/v1/courses/<id>/contents/<id>/children", api.contents(cid, folder["id"])) or []
            handler_ids.update(_enum_values(kids, lambda i: (i.get("contentHandler") or {}).get("id")))
        cols = await check("gradebook_columns", "/learn/api/public/v2/courses/<id>/gradebook/columns", api.columns(cid)) or []
        grading_types.update(_enum_values(cols, lambda c: (c.get("grading") or {}).get("type")))
        for c in cols[:1]:
            column_keys.update(c.keys())
        cats = await check("gradebook_categories", "/learn/api/public/v1/courses/<id>/gradebook/categories", api.categories(cid))
        if isinstance(cats, dict):
            category_titles.update(v for v in cats.values() if v)
        await check("my_grades", "/learn/api/public/v2/courses/<id>/gradebook/users/<id>", api.my_grades(cid))
        await check("announcements", "/learn/api/public/v1/courses/<id>/announcements", api.announcements(cid))
        await check("rubrics", "/learn/api/public/v1/courses/<id>/rubrics", api._paged(f"/learn/api/public/v1/courses/{cid}/rubrics"))
        if cols:
            await check("my_attempts", "/learn/api/public/v2/courses/<id>/gradebook/columns/<id>/attempts?userId=<id>", api.my_attempts(cid, cols[0]["id"]))
        discs = await check("discussions", "/learn/api/public/v1/courses/<id>/discussions", api.discussions(cid)) or []
        if discs:
            msgs = await check("discussion_messages", "/learn/api/public/v1/courses/<id>/discussions/<id>/messages", api.discussion_messages(cid, discs[0]["id"])) or []
            if msgs and msgs[0].get("userId"):
                await check("course_member_role", "/learn/api/public/v1/courses/<id>/users/<id>", api._get(f"/learn/api/public/v1/courses/{cid}/users/{msgs[0]['userId']}"))
        for col in cols[:8]:
            try:
                attempts = await api.my_attempts(cid, col["id"])
            except OstathlyError:
                continue
            graded = [a for a in attempts if a.get("status") not in (None, "InProgress")]
            if graded:
                a = graded[0]
                status, _ = await api.attempt_rubric_evaluation(cid, col["id"], a["id"])
                report.setdefault("rubric_evaluation_status", []).append(status)
                await check("attempt_files", "/learn/api/public/v2/courses/<id>/gradebook/attempts/<id>/files", api._paged(f"/learn/api/public/v2/courses/{cid}/gradebook/attempts/{a['id']}/files"))
                break
    from .timeutil import days_from_now, now_utc, to_iso

    await check("calendar", "/learn/api/public/v1/calendars/items", api.calendar_items(to_iso(now_utc()), to_iso(days_from_now(14))))
    report["content_handler_ids"] = sorted(handler_ids)
    report["gradebook_category_titles"] = sorted(category_titles)
    report["grading_types"] = sorted(grading_types)
    report["gradebook_column_keys"] = sorted(column_keys)
    report["requests_sent"] = len(conn.client.requests_sent)
    report["non_get_requests"] = [m for m, _ in conn.client.requests_sent if m != "GET"]
    return report
