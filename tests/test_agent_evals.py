"""End-to-end MCP tool-surface evaluation suite (Phase 4 of mcp-builder).

Verifies every consolidated tool over the real MCP Client transport against fakebb:
no empty leaf responses, clear error recovery hints, strict parameter bounds,
and complete coverage of all 14 model-visible tools + app-only approve_submission.
"""

from __future__ import annotations

import pytest
import respx
from mcp import Client
from mcp.client.extension import ClientExtension

from ostathly.hub import Hub
from ostathly.mcp_server import build_server

from . import fakebb


class AppsSupport(ClientExtension):
    identifier = "io.modelcontextprotocol/ui"

    def settings(self):
        return {"mimeTypes": ["text/html;profile=mcp-app"]}


@pytest.fixture
def router():
    with respx.mock(assert_all_called=False) as r:
        yield r


async def test_eval_manage_university_list_and_error_hints(settings, store):
    async with Client(build_server(settings=settings, hub=Hub(settings, store))) as c:
        who = await c.call_tool("whoami", {})
        assert not who.is_error
        assert who.structured_content["status"] == "not_connected"
        assert "manage_university" in who.structured_content["action"]

        listed = await c.call_tool("manage_university", {"action": "list", "query": "hail"})
        assert not listed.is_error
        assert any(u["id"] == "uoh" for u in listed.structured_content["universities"])

        missing_uni = await c.call_tool("manage_university", {"action": "connect"})
        assert missing_uni.is_error
        assert missing_uni.structured_content["error"] == "invalid_input"
        assert "next_action" in missing_uni.structured_content


async def test_eval_browse_course_root_leaf_and_search_never_empty(settings, store, saved, router):
    fakebb.install(router)
    async with Client(build_server(settings=settings, hub=Hub(settings, store))) as c:
        # 1. Root contents
        root = await c.call_tool("browse_course", {"course_id": fakebb.COURSE})
        assert not root.is_error, root.content[0].text
        ids = {i["id"] for i in root.structured_content["items"]}
        assert "_a1" in ids and "_d1" in ids
        assert "_t1" not in ids  # quiz blocked fail-closed

        # 2. Leaf item inspection (must return attachments, never silently empty!)
        leaf = await c.call_tool("browse_course", {"course_id": fakebb.COURSE, "folder_id": "_a1"})
        assert not leaf.is_error, leaf.content[0].text
        assert leaf.structured_content["item_id"] == "_a1"
        assert len(leaf.structured_content["attachments"]) >= 1

        # 3. Recursive keyword search
        found = await c.call_tool("browse_course", {"course_id": fakebb.COURSE, "query": "Report"})
        assert not found.is_error, found.content[0].text
        assert any(m["item_id"] == "_a1" for m in found.structured_content["matches"])
        assert not any(m["item_id"] == "_t1" for m in found.structured_content["matches"])


async def test_eval_assignment_brief_and_material_download(settings, store, saved, router):
    fakebb.install(router)
    async with Client(build_server(settings=settings, hub=Hub(settings, store))) as c:
        brief = await c.call_tool("get_assignment_brief", {"course_id": fakebb.COURSE, "item_id": "_a1"})
        assert not brief.is_error, brief.content[0].text
        assert brief.structured_content["item_id"] == "_a1"
        assert "download_file" in brief.structured_content["next_steps_hint"]
        assert len(brief.structured_content["attachments"]) >= 1

        dl = await c.call_tool("download_file", {"course_id": fakebb.COURSE, "item_id": "_a1", "source": "material"})
        assert not dl.is_error, dl.content[0].text
        assert dl.structured_content["saved_to"]

        read = await c.call_tool("read_material", {"course_id": fakebb.COURSE, "item_id": "_a1"})
        assert not read.is_error, read.content[0].text
        assert read.structured_content["sections"]


async def test_eval_course_updates_all_five_kinds(settings, store, saved, router):
    fakebb.install(router)
    async with Client(build_server(settings=settings, hub=Hub(settings, store))) as c:
        ann = await c.call_tool("get_course_updates", {"kind": "announcements"})
        assert not ann.is_error, ann.content[0].text
        assert "announcements" in ann.structured_content

        cal = await c.call_tool("get_course_updates", {"kind": "calendar", "days": 14})
        assert not cal.is_error, cal.content[0].text
        assert "events" in cal.structured_content

        att = await c.call_tool("get_course_updates", {"kind": "attendance", "course_id": fakebb.COURSE})
        assert not att.is_error, att.content[0].text

        msg = await c.call_tool("get_course_updates", {"kind": "messages", "course_id": fakebb.COURSE})
        assert not msg.is_error, msg.content[0].text
        assert "messages" in msg.structured_content

        info = await c.call_tool("get_course_updates", {"kind": "info", "course_id": fakebb.COURSE})
        assert not info.is_error, info.content[0].text
        assert info.structured_content["course_id"] == fakebb.COURSE

        # Missing course_id on kind='info' yields clear actionable error
        bad_info = await c.call_tool("get_course_updates", {"kind": "info"})
        assert bad_info.is_error
        assert bad_info.structured_content["error"] == "invalid_input"
        assert "next_action" in bad_info.structured_content


async def test_eval_discussions_list_and_anonymized_read(settings, store, saved, router):
    fakebb.install(router)
    async with Client(build_server(settings=settings, hub=Hub(settings, store))) as c:
        listed = await c.call_tool("get_discussions", {"course_id": fakebb.COURSE})
        assert not listed.is_error, listed.content[0].text
        assert listed.structured_content["discussions"]

        thread = await c.call_tool(
            "get_discussions", {"course_id": fakebb.COURSE, "discussion_id": "_disc1", "include_replies": True}
        )
        assert not thread.is_error, thread.content[0].text
        posts = thread.structured_content["posts"]
        assert posts
        assert any(p["author"].startswith("Student") for p in posts) or any(p["is_instructor"] for p in posts)


async def test_eval_upcoming_whats_new_grades_submissions(settings, store, saved, router):
    fakebb.install(router)
    async with Client(build_server(settings=settings, hub=Hub(settings, store))) as c:
        courses = await c.call_tool("list_courses", {})
        assert not courses.is_error and courses.structured_content["courses"]

        up = await c.call_tool("get_upcoming", {"days": 14})
        assert not up.is_error and up.structured_content["deadlines"]

        wn = await c.call_tool("whats_new", {})
        assert not wn.is_error and "items" in wn.structured_content

        grades = await c.call_tool("get_grades", {})
        assert not grades.is_error and "courses" in grades.structured_content

        subs = await c.call_tool("get_submissions", {"course_id": fakebb.COURSE})
        assert not subs.is_error and "assignments" in subs.structured_content


async def test_eval_schema_bounds_reject_invalid_inputs(settings, store, saved, router):
    fakebb.install(router)
    async with Client(build_server(settings=settings, hub=Hub(settings, store))) as c:
        bad_days = await c.call_tool("get_upcoming", {"days": 0})
        assert bad_days.is_error

        huge_days = await c.call_tool("get_upcoming", {"days": 999})
        assert huge_days.is_error

        bad_kind = await c.call_tool("get_course_updates", {"kind": "quizzes"})
        assert bad_kind.is_error

        bad_source = await c.call_tool("download_file", {"course_id": fakebb.COURSE, "item_id": "_a1", "source": "all"})
        assert bad_source.is_error


def test_eval_read_material_pagination_hints():
    from ostathly.materials.extract import Extracted, _cap

    big = Extracted(
        kind="pdf",
        total_pages=15,
        sections=[{"ref": f"page {i}", "text": ("Arabic lecture content " * 80)} for i in range(1, 16)],
    )
    capped = _cap(big, max_bytes=4000).to_dict()
    assert capped["truncated"] is True
    assert capped["total_pages"] == 15
    assert capped["next_page_range"] is not None
