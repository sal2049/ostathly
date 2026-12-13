"""Read endpoints of Blackboard Learn, used with the student's own session.

Every call has a public REST variant and, where it exists, the private Ultra variant as a
fallback (which variant works with a cookie session is confirmed by `ostathly probe`).
"""

from __future__ import annotations

import html
import json
import re
import time
from typing import Any
from urllib.parse import urlsplit, parse_qsl

from ..errors import NotFound, OstathlyError
from .http import GuardedClient

CACHE_TTL = 300  # seconds; course data is never written to disk


class BlackboardAPI:
    def __init__(self, client: GuardedClient, user_id: str) -> None:
        self.client = client
        self.user_id = user_id
        self._cache: dict[str, tuple[float, Any]] = {}

    # ------------------------------------------------------------------ plumbing
    async def _get(self, path: str, params: dict[str, Any] | None = None, *, cache: bool = True) -> Any:
        key = path + "?" + "&".join(f"{k}={v}" for k, v in sorted((params or {}).items()))
        hit = self._cache.get(key)
        if cache and hit and time.monotonic() - hit[0] < CACHE_TTL:
            return hit[1]
        data = await self.client.get_json(path, params)
        if cache:
            self._cache[key] = (time.monotonic(), data)
        return data

    async def _first(self, variants: list[tuple[str, dict[str, Any] | None]]) -> Any:
        last: Exception | None = None
        for path, params in variants:
            try:
                return await self._get(path, params)
            except (NotFound, OstathlyError) as exc:
                if exc.code in {"session_expired", "rate_limited", "university_unavailable", "forbidden_request"}:
                    raise
                last = exc
        raise last or NotFound("Not found on Blackboard.")

    async def _paged(self, path: str, params: dict[str, Any] | None = None, *, max_pages: int = 5) -> list[dict]:
        out: list[dict] = []
        p = dict(params or {})
        for _ in range(max_pages):
            data = await self._get(path, p)
            out.extend(data.get("results", []) if isinstance(data, dict) else [])
            nxt = (data.get("paging") or {}).get("nextPage") if isinstance(data, dict) else None
            if not nxt:
                break
            parts = urlsplit(nxt)
            path, p = parts.path, dict(parse_qsl(parts.query))
        return out

    # ------------------------------------------------------------------ identity
    async def me(self) -> dict:
        return await self._first([("/learn/api/public/v1/users/me", None), ("/learn/api/v1/users/me", None)])

    # ------------------------------------------------------------------ courses
    async def memberships(self) -> list[dict]:
        uid = self.user_id
        try:
            return await self._paged(f"/learn/api/public/v1/users/{uid}/courses", {"expand": "course", "limit": 100})
        except NotFound:
            return await self._paged(f"/learn/api/v1/users/{uid}/memberships", {"expand": "course", "limit": 100})

    async def course(self, course_id: str) -> dict:
        return await self._first(
            [(f"/learn/api/public/v3/courses/{course_id}", None), (f"/learn/api/public/v2/courses/{course_id}", None)]
        )

    async def term(self, term_id: str) -> dict | None:
        try:
            return await self._get(f"/learn/api/public/v1/terms/{term_id}")
        except OstathlyError:
            return None

    # ------------------------------------------------------------------ content
    async def contents(self, course_id: str, parent_id: str | None = None) -> list[dict]:
        if parent_id:
            return await self._paged(f"/learn/api/public/v1/courses/{course_id}/contents/{parent_id}/children")
        return await self._paged(f"/learn/api/public/v1/courses/{course_id}/contents")

    async def content(self, course_id: str, content_id: str) -> dict:
        return await self._get(f"/learn/api/public/v1/courses/{course_id}/contents/{content_id}")

    async def attachments(self, course_id: str, content_id: str, item: dict | None = None) -> list[dict]:
        """The item's attachments, plus files embedded in its body (how Ultra documents and assignments carry files)."""
        try:
            atts = await self._paged(f"/learn/api/public/v1/courses/{course_id}/contents/{content_id}/attachments")
        except NotFound:
            atts = []
        except OstathlyError as exc:
            if exc.extra.get("status") != 400:  # Ultra assignments and links: Blackboard allows attachments only on files/documents
                raise
            atts = []
        return atts + (embedded_files(item.get("body"), self.client.host) if item else [])

    async def download_attachment(self, course_id: str, content_id: str, att: dict, max_bytes: int):
        path = att.get("path") or f"/learn/api/public/v1/courses/{course_id}/contents/{content_id}/attachments/{att['id']}/download"
        return await self.client.get_bytes(path, max_bytes=max_bytes)

    # ------------------------------------------------------------------ gradebook
    async def columns(self, course_id: str) -> list[dict]:
        return await self._paged(f"/learn/api/public/v2/courses/{course_id}/gradebook/columns")

    async def column(self, course_id: str, column_id: str) -> dict:
        return await self._get(f"/learn/api/public/v2/courses/{course_id}/gradebook/columns/{column_id}")

    async def categories(self, course_id: str) -> dict[str, str]:
        """category id -> title. Empty when the endpoint is not available."""
        for path in (
            f"/learn/api/public/v1/courses/{course_id}/gradebook/categories",
            f"/learn/api/v1/courses/{course_id}/gradebook/categories",
        ):
            try:
                items = await self._paged(path)
            except OstathlyError as exc:
                if exc.code == "session_expired":
                    raise
                continue
            return {str(c.get("id")): str(c.get("title") or c.get("name") or "") for c in items}
        return {}

    async def column_category_title(self, course_id: str, column: dict) -> str | None:
        cat_id = column.get("gradebookCategoryId") or (column.get("grading") or {}).get("gradebookCategoryId")
        if not cat_id:
            return None
        return (await self.categories(course_id)).get(str(cat_id))

    async def my_grades(self, course_id: str) -> list[dict]:
        try:
            return await self._paged(f"/learn/api/public/v2/courses/{course_id}/gradebook/users/{self.user_id}")
        except NotFound:
            return []

    async def my_attempts(self, course_id: str, column_id: str) -> list[dict]:
        try:
            return await self._paged(
                f"/learn/api/public/v2/courses/{course_id}/gradebook/columns/{column_id}/attempts",
                {"userId": self.user_id},
            )
        except OstathlyError as exc:
            if exc.code == "session_expired":
                raise
            if isinstance(exc, NotFound) or exc.extra.get("status") in (403, 404):
                return []
            raise

    async def rubric_for_column(self, course_id: str, column_id: str) -> dict | None:
        """Best effort: find a rubric associated with the column. None if not visible to students."""
        try:
            rubrics = await self._paged(f"/learn/api/public/v1/courses/{course_id}/rubrics")
        except OstathlyError as exc:
            if exc.code == "session_expired":
                raise
            return None
        for r in rubrics[:20]:
            rid = r.get("id")
            try:
                assoc = await self._paged(f"/learn/api/public/v1/courses/{course_id}/rubrics/{rid}/associations")
            except OstathlyError:
                continue
            for a in assoc:
                entity = a.get("associationEntity") or {}
                if entity.get("gradebookColumnId") == column_id:
                    return r
        return None

    async def attempt_rubric_evaluation(self, course_id: str, column_id: str, attempt_id: str) -> tuple[str, Any]:
        """Returns (status, data): status is available | restricted | unavailable."""
        restricted = False
        for path in (
            f"/learn/api/public/v1/courses/{course_id}/gradebook/columns/{column_id}/attempts/{attempt_id}/rubricEvaluation",
            f"/learn/api/v1/courses/{course_id}/gradebook/columns/{column_id}/attempts/{attempt_id}/rubricEvaluation",
            f"/learn/api/v1/courses/{course_id}/gradebook/attempts/{attempt_id}/rubricEvaluation",
        ):
            try:
                return "available", await self._get(path)
            except OstathlyError as exc:
                if exc.code == "session_expired":
                    raise
                if exc.extra.get("status") == 403:
                    restricted = True
        return ("restricted" if restricted else "unavailable"), None

    async def attempt_files(self, course_id: str, attempt_id: str) -> list[dict]:
        rows: list[dict] = []
        seen: set[str] = set()
        try:
            public_files = await self._paged(
                f"/learn/api/public/v2/courses/{course_id}/gradebook/attempts/{attempt_id}/files"
            )
            for f in public_files:
                fid = str(f.get("id") or "")
                if fid and fid not in seen:
                    seen.add(fid)
                    rows.append(f)
        except OstathlyError as exc:
            if exc.code == "session_expired":
                raise

        # Blackboard Ultra puts submitted student files inside the v1 attempt payload
        # (`studentSubmissionFiles`, with same-host `/bbcswebdav/xid-...` permanentUrl).
        if not rows:
            try:
                detail = await self._get(f"/learn/api/v1/courses/{course_id}/gradebook/attempts/{attempt_id}")
            except OstathlyError as exc:
                if exc.code == "session_expired":
                    raise
                return rows
            if isinstance(detail, dict):
                for key in ("studentSubmissionFiles", "feedbackFiles", "instructorFiles"):
                    entries = detail.get(key)
                    if not isinstance(entries, list):
                        continue
                    for entry in entries:
                        if not isinstance(entry, dict):
                            continue
                        fobj = entry.get("file") if isinstance(entry.get("file"), dict) else {}
                        fid = str(entry.get("id") or fobj.get("existingFileReference") or entry.get("bbFileUuid") or "")
                        if not fid or fid in seen:
                            continue
                        name = entry.get("name") or fobj.get("fileName") or entry.get("linkName") or "file"
                        perm_url = fobj.get("permanentUrl") or entry.get("permanentUrl") or ""
                        dl_path = None
                        if isinstance(perm_url, str) and perm_url:
                            parsed = urlsplit(perm_url)
                            same_host = not parsed.hostname or parsed.hostname.lower() == self.client.host.lower()
                            if same_host and parsed.path.startswith("/bbcswebdav/"):
                                dl_path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
                        seen.add(fid)
                        rows.append(
                            {
                                "id": fid,
                                "name": name,
                                "fileName": fobj.get("fileName") or name,
                                "mimeType": fobj.get("mimeType") or "",
                                "fileType": entry.get("fileType") or ("STUDENT" if key == "studentSubmissionFiles" else "INSTRUCTOR"),
                                "download_path": dl_path,
                            }
                        )
        return rows

    async def download_attempt_file(
        self, course_id: str, attempt_id: str, file_id: str, max_bytes: int, meta: dict | None = None
    ):
        dl_path = (meta or {}).get("download_path")
        if isinstance(dl_path, str) and dl_path.startswith("/bbcswebdav/"):
            return await self.client.get_bytes(dl_path, max_bytes=max_bytes)
        return await self.client.get_bytes(
            f"/learn/api/public/v2/courses/{course_id}/gradebook/attempts/{attempt_id}/files/{file_id}/download",
            max_bytes=max_bytes,
        )

    # ------------------------------------------------------------------ discussions (Ultra)
    async def discussions(self, course_id: str) -> list[dict]:
        return await self._paged(f"/learn/api/public/v1/courses/{course_id}/discussions")

    async def discussion(self, course_id: str, discussion_id: str) -> dict:
        return await self._get(f"/learn/api/public/v1/courses/{course_id}/discussions/{discussion_id}")

    async def discussion_messages(self, course_id: str, discussion_id: str) -> list[dict]:
        return await self._paged(f"/learn/api/public/v1/courses/{course_id}/discussions/{discussion_id}/messages", max_pages=3)

    async def discussion_replies(self, course_id: str, discussion_id: str, message_id: str) -> list[dict]:
        try:
            return await self._paged(
                f"/learn/api/public/v1/courses/{course_id}/discussions/{discussion_id}/messages/{message_id}/replies",
                max_pages=2,
            )
        except NotFound:
            return []

    async def course_role(self, course_id: str, user_id: str) -> str | None:
        """The role of a course member, or None when students may not see memberships."""
        try:
            m = await self._get(f"/learn/api/public/v1/courses/{course_id}/users/{user_id}")
        except OstathlyError as exc:
            if exc.code == "session_expired":
                raise
            return None
        return m.get("courseRoleId")

    # ------------------------------------------------------------------ announcements & calendar
    async def announcements(self, course_id: str) -> list[dict]:
        try:
            return await self._paged(f"/learn/api/public/v1/courses/{course_id}/announcements", max_pages=2)
        except NotFound:
            return []

    async def calendar_items(self, since_iso: str, until_iso: str) -> list[dict]:
        items: list[dict] = []
        try:
            items = await self._paged(
                "/learn/api/public/v1/calendars/items",
                {"since": since_iso, "until": until_iso, "limit": 200},
            )
        except OstathlyError as exc:
            if exc.code == "session_expired":
                raise
        if items:
            return items
        try:
            return await self._paged(
                "/learn/api/v1/calendars/calendarItems",
                {"since": since_iso, "until": until_iso, "limit": 100},
                max_pages=2,
            )
        except OstathlyError as exc:
            if exc.code == "session_expired":
                raise
            return []

    # ------------------------------------------------------------------ attendance, instructors, groups, messages
    async def meetings(self, course_id: str) -> list[dict]:
        try:
            return await self._paged(f"/learn/api/public/v1/courses/{course_id}/meetings", max_pages=3)
        except OstathlyError as exc:
            if exc.code == "session_expired":
                raise
            return []

    async def meeting_attendance(self, course_id: str, meeting_id: str | int) -> dict | None:
        try:
            return await self._get(f"/learn/api/public/v1/courses/{course_id}/meetings/{meeting_id}/users/{self.user_id}")
        except OstathlyError as exc:
            if exc.code == "session_expired":
                raise
            return None

    async def instructors(self, course_id: str) -> list[dict]:
        try:
            rows = await self._paged(
                f"/learn/api/public/v1/courses/{course_id}/users",
                {"role": "Instructor", "expand": "user"},
                max_pages=2,
            )
        except OstathlyError as exc:
            if exc.code == "session_expired":
                raise
            return []
        return [r for r in rows if (r.get("courseRoleId") or "Instructor") in ("Instructor", "TeachingAssistant", "Grader", "P")]

    async def groups(self, course_id: str) -> list[dict]:
        try:
            return await self._paged(f"/learn/api/public/v1/courses/{course_id}/groups", max_pages=2)
        except OstathlyError as exc:
            if exc.code == "session_expired":
                raise
            return []

    async def course_messages(self, course_id: str) -> list[dict]:
        try:
            return await self._paged(f"/learn/api/v1/courses/{course_id}/conversations", max_pages=2)
        except OstathlyError as exc:
            if exc.code == "session_expired":
                raise
            return []


_BBFILE = re.compile(r"<a\b[^>]*?data-bbfile=\"([^\"]+)\"[^>]*>", re.I)
_HREF = re.compile(r"\bhref=\"([^\"]+)\"", re.I)


def embedded_files(body: str | None, host: str) -> list[dict]:
    """Files embedded in an Ultra body as <a data-bbfile=...>, kept only when they live on this Blackboard host."""
    out: list[dict] = []
    for m in _BBFILE.finditer(body or ""):
        try:
            meta = json.loads(html.unescape(m.group(1)))
        except ValueError:
            continue
        href = _HREF.search(m.group(0))
        url = urlsplit(html.unescape(href.group(1)) if href else "")
        if url.hostname != host or not url.path.startswith("/bbcswebdav/"):
            continue
        out.append({
            "id": f"embedded-{len(out) + 1}",
            "fileName": meta.get("linkName") or meta.get("displayName") or "file",
            "mimeType": meta.get("mimeType", ""),
            "path": url.path + (f"?{url.query}" if url.query else ""),
        })
    return out
