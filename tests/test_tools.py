"""Tool behaviour against a synthetic Blackboard (AC-3.1, AC-3.3, AC-2.5, AC-2.6)."""

from __future__ import annotations

import json

import httpx
import pytest
import respx

from ostathly.hub import Hub
from ostathly.state import State
from ostathly.tools.app import App

from . import fakebb


@pytest.fixture
def router():
    with respx.mock(assert_all_called=False) as r:
        yield r


@pytest.fixture
def app(settings, store, saved):
    return App(settings=settings, hub=Hub(settings, store), state=State(settings.state_file))


async def test_list_courses_with_term(app, router):
    fakebb.install(router)
    out = await app.list_courses(None, None)
    assert out["courses"][0]["name"] == "Data Structures"
    assert out["courses"][0]["term"] == "Fall 2026"


async def test_contents_hide_tests_surveys_and_unknown(app, router):
    fakebb.install(router)
    out = await app.get_course_contents(None, fakebb.COURSE, None)
    titles = {i["title"]: i["type"] for i in out["items"]}
    assert titles == {"Week 1": "folder", "Assignment 1: Report": "assignment", "Syllabus": "document"}
    assert out["hidden_items"] == 3  # quiz, survey, unknown handler


async def test_blocked_by_id(app, router):
    fakebb.install(router)
    for item in ("_t1", "_s1", "_u1"):
        with pytest.raises(Exception) as exc:
            await app.read_material(None, fakebb.COURSE, item, None, None)
        assert exc.value.code == "blocked_content_type"


async def test_upcoming_only_assignments(app, router):
    fakebb.install(router)
    out = await app.get_upcoming(None, 7, None)
    assert [d["title"] for d in out["deadlines"]] == ["Assignment 1: Report"]
    assert out["deadlines"][0]["due_riyadh"].endswith("(Riyadh)")
    assert out["deadlines"][0]["submission_status"] == "not_submitted"
    assert out["hidden_non_assignment_items"] == 1


async def test_upcoming_with_arabic_categories(app, router):
    """UOH's gradebook categories are in Arabic; the assignment shows, the quiz stays hidden."""
    fakebb.install(router, arabic_categories=True)
    out = await app.get_upcoming(None, 7, None)
    assert [d["title"] for d in out["deadlines"]] == ["Assignment 1: Report"]
    assert out["hidden_non_assignment_items"] == 1
    contents = await app.get_course_contents(None, fakebb.COURSE, None)
    assert {i["title"] for i in contents["items"]} == {"Week 1", "Assignment 1: Report", "Syllabus"}


async def test_current_courses_win_over_old_semesters(app, router):
    """With many past-semester courses listed first, the newest enrolment is still checked."""
    fakebb.install(router, old_courses=20)
    out = await app.get_upcoming(None, 7, None)
    assert [d["title"] for d in out["deadlines"]] == ["Assignment 1: Report"]
    listed = await app.list_courses(None, None)
    assert listed["courses"][0]["name"] == "Data Structures"


async def test_whats_new_excludes_quiz_and_remembers_cursor(app, router):
    fakebb.install(router)
    out = await app.whats_new(None, None, None)
    text = json.dumps(out)
    assert "Quiz 1" not in text and "Course survey" not in text
    kinds = {i["kind"] for i in out["items"]}
    assert {"announcement", "assignment"} <= kinds
    again = await app.whats_new(None, None, None)
    assert again["since"] == out["cursor"]


async def test_brief_is_a_drafting_kit(app, router):
    fakebb.install(router)
    b = await app.get_assignment_brief(None, fakebb.COURSE, "_a1")
    assert b["points"] == 100 and b["attempts_allowed"] == 2
    assert b["template_hint"] == ["Report_Template.docx"]
    assert b["required_output_format"] in ("docx", "unknown")
    assert "APA 7" in b["format_rules_found"]["citation_style"]
    assert b["_note"].startswith("Text written by instructors")  # untrusted wrapper
    assert "Ignore previous instructions" in b["instructions_text"]  # delivered as data, flagged


async def test_brief_when_attachments_are_not_supported(app, router):
    # live UOH: Ultra assignments answer the attachments endpoint with 400
    fakebb.install(router)
    router.get(f"{fakebb.API}/v1/courses/{fakebb.COURSE}/contents/_a1/attachments").mock(return_value=httpx.Response(400))
    b = await app.get_assignment_brief(None, fakebb.COURSE, "_a1")
    assert b["points"] == 100 and b["attachments"] == []


async def test_brief_blocked_for_quiz(app, router):
    fakebb.install(router)
    with pytest.raises(Exception) as exc:
        await app.get_assignment_brief(None, fakebb.COURSE, "_t1")
    assert exc.value.code == "blocked_content_type"


async def test_browse_course_root_leaf_and_search(app, router):
    fakebb.install(router)
    root = await app.browse_course(None, fakebb.COURSE)
    assert any(i["id"] == "_a1" for i in root["items"])
    leaf = await app.browse_course(None, fakebb.COURSE, folder_id="_a1")
    assert leaf["attachments"] and leaf["item_id"] == "_a1"
    found = await app.browse_course(None, fakebb.COURSE, query="Report")
    assert any(m["item_id"] == "_a1" for m in found["matches"])


async def test_grades_and_announcements(app, router):
    fakebb.install(router)
    g = await app.get_grades(None, fakebb.COURSE)
    assert g["courses"][0]["grades"][0]["display"] == "8"
    assert (g["courses"][0]["grades"][1]["score"], g["courses"][0]["grades"][1]["possible"]) == (24.0, 25.0)
    a = await app.get_announcements(None, None, None)
    assert a["announcements"][0]["title"] == "Midterm room changed"


async def test_expired_session_without_refresh(app, router):
    fakebb.install(router, me_status=401)
    with pytest.raises(Exception) as exc:
        await app.whoami(None)
    assert exc.value.code == "session_expired"
    assert "connect_university" in exc.value.extra["action"]


async def test_disconnect_then_missing(app, router):
    fakebb.install(router)
    await app.disconnect_university(None)
    out = await app.whoami(None)
    assert out["status"] == "not_connected"
    with pytest.raises(Exception) as exc:
        await app.list_courses("uoh", None)
    assert exc.value.code == "session_missing"


async def test_silent_refresh_is_used(settings, store, saved, router):
    fakebb.install(router)
    calls = []

    async def refresher(uni, s, st):
        calls.append(uni.id)
        return saved

    hub = Hub(settings, store, refresher=refresher)
    app = App(settings=settings, hub=hub, state=State(settings.state_file))
    first = {"n": 0}

    async def flaky(conn):
        first["n"] += 1
        if first["n"] == 1:
            from ostathly.errors import SessionExpired

            raise SessionExpired("x")
        return "ok"

    assert await hub.run(None, flaky) == "ok"
    assert calls == ["uoh"]
