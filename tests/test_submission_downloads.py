"""Unit tests for Blackboard Ultra student submission downloads, 404 safety, Hub hot-reload, and list_courses cap."""

from __future__ import annotations

import os
import time
from pathlib import Path

import httpx
import pytest

from ostathly.blackboard.http import reset_limits
from ostathly.config import Settings
from ostathly.hub import Hub
from ostathly.session.store import SessionRecord, SessionStore
from ostathly.state import State
from ostathly.tools.app import App


def _make_settings(tmp_path: Path) -> Settings:
    return Settings(
        home=tmp_path / ".ostathly",
        output_dir=tmp_path / "Output",
        downloads_dir=tmp_path / "Downloads",
        submit_roots=(tmp_path / "Output", tmp_path / "Downloads"),
        rate_per_second=1000.0,
        burst=1000,
        max_in_flight=4,
        keepalive_minutes=0,
        enable_submit=True,
    )


def _save_session(settings: Settings, cookie_val: str = "v1") -> SessionStore:
    store = SessionStore(settings)
    rec = SessionRecord(
        university_id="uoh",
        base_url="https://uoh.blackboard.com",
        host="uoh.blackboard.com",
        bb_user_id="_1_1",
        display_name="Student",
        identity_hash="abc123",
        cookies=[{"name": "BbRouter", "value": cookie_val, "domain": "uoh.blackboard.com", "path": "/"}],
        user_agent="TestUA/1.0",
        minted_at="2026-12-13T12:00:00Z",
        last_verified_at="2026-12-13T12:00:00Z",
    )
    store.save(rec)
    return store


@pytest.mark.asyncio
async def test_ultra_submission_files_and_one_call_download(tmp_path: Path) -> None:
    reset_limits()
    settings = _make_settings(tmp_path)
    store = _save_session(settings)

    docx_bytes = b"PK\x03\x04fake-monthly-report-1-docx"

    def handler(req: httpx.Request) -> httpx.Response:
        p = req.url.path
        if p == "/learn/api/public/v1/users/_1_1/courses":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "courseId": "_c1",
                            "courseRoleId": "Student",
                            "created": "2026-09-01T00:00:00Z",
                            "course": {
                                "id": "_c1",
                                "name": "COOP Training",
                                "courseId": "AINT401",
                                "availability": {"available": "Yes"},
                            },
                        }
                    ]
                },
            )
        if p == "/learn/api/public/v1/courses/_c1/contents/_i1":
            return httpx.Response(
                200,
                json={
                    "id": "_i1",
                    "title": "1st Month Report",
                    "contentHandler": {"id": "resource/x-bb-assignment", "gradeColumnId": "_col1"},
                },
            )
        if p == "/learn/api/public/v1/courses/_c1/contents/_i5":
            return httpx.Response(
                200,
                json={
                    "id": "_i5",
                    "title": "5th Month Report",
                    "contentHandler": {"id": "resource/x-bb-assignment", "gradeColumnId": "_col5"},
                },
            )
        if p == "/learn/api/public/v2/courses/_c1/gradebook/columns/_col1/attempts":
            return httpx.Response(
                200,
                json={"results": [{"id": "_att1", "status": "NeedsGrading", "created": "2026-11-07T23:07:07Z"}]},
            )
        if p == "/learn/api/public/v2/courses/_c1/gradebook/columns/_col5/attempts":
            return httpx.Response(404, json={"status": 404, "message": "Not found"})
        if p == "/learn/api/public/v2/courses/_c1/gradebook/attempts/_att1/files":
            return httpx.Response(404, json={"status": 404, "message": "Not found"})
        if p == "/learn/api/v1/courses/_c1/gradebook/attempts/_att1":
            return httpx.Response(
                200,
                json={
                    "id": "_att1",
                    "studentSubmissionFiles": [
                        {
                            "id": "_file1",
                            "name": "Monthly Report 1.docx",
                            "fileType": "STUDENT",
                            "file": {
                                "fileName": "Monthly Report 1.docx",
                                "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                                "permanentUrl": "https://uoh.blackboard.com/bbcswebdav/xid-999_1",
                            },
                        }
                    ],
                },
            )
        if p == "/bbcswebdav/xid-999_1":
            return httpx.Response(
                200,
                content=docx_bytes,
                headers={"content-type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
            )
        return httpx.Response(404, json={"status": 404, "path": p})

    hub = Hub(settings, store, transport=httpx.MockTransport(handler))
    app = App(settings, hub, State(settings.state_file))
    try:
        # 1. get_submission_status exposes submitted files
        st = await app.get_submission_status("uoh", "_c1", "_i1")
        assert len(st["attempts"]) == 1
        assert st["attempts"][0]["files"][0]["file_id"] == "_file1"
        assert st["attempts"][0]["files"][0]["name"] == "Monthly Report 1.docx"

        # 2. Unsubmitted item returning 404 on my_attempts returns empty attempts cleanly
        st5 = await app.get_submission_status("uoh", "_c1", "_i5")
        assert st5["attempts"] == []

        # 3. download_submission_file works in 1 call with omitted attempt_id & file_id
        dl = await app.download_submission_file("uoh", "_c1", "_i1")
        assert dl["attempt_id"] == "_att1"
        assert dl["file_id"] == "_file1"
        assert dl["name"] == "Monthly Report 1.docx"
        assert Path(dl["saved_to"]).read_bytes() == docx_bytes
    finally:
        await hub.aclose()


@pytest.mark.asyncio
async def test_hub_hot_reloads_refreshed_session_from_disk(tmp_path: Path) -> None:
    reset_limits()
    settings = _make_settings(tmp_path)
    store = _save_session(settings, cookie_val="old-cookie")

    hub = Hub(settings, store, transport=httpx.MockTransport(lambda req: httpx.Response(200, json={})))
    try:
        c1 = await hub.connection("uoh")
        assert c1.record.cookies[0]["value"] == "old-cookie"

        # Simulate external `ostathly login uoh` refreshing session file on disk
        _save_session(settings, cookie_val="fresh-cookie")
        p = store._path("uoh")
        future_ns = time.time_ns() + 2_000_000_000
        os.utime(p, ns=(future_ns, future_ns))

        c2 = await hub.connection("uoh")
        assert c2.record.cookies[0]["value"] == "fresh-cookie"
        assert c2 is not c1
    finally:
        await hub.aclose()


@pytest.mark.asyncio
async def test_list_courses_focuses_on_current_semester_by_default(tmp_path: Path) -> None:
    reset_limits()
    settings = _make_settings(tmp_path)
    store = _save_session(settings)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/learn/api/public/v1/users/_1_1/courses":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "courseId": "_c_now_1",
                            "courseRoleId": "Student",
                            "created": "2026-09-02T00:00:00Z",
                            "course": {
                                "id": "_c_now_1",
                                "name": "COOP Training",
                                "courseId": "AINT401",
                                "termId": "_term_2026_1",
                                "availability": {"available": "Yes"},
                            },
                        },
                        {
                            "courseId": "_c_now_2",
                            "courseRoleId": "Student",
                            "created": "2026-09-01T00:00:00Z",
                            "course": {
                                "id": "_c_now_2",
                                "name": "Graduation Project I",
                                "courseId": "AINT470",
                                "termId": "_term_2026_1",
                                "availability": {"available": "Yes"},
                            },
                        },
                        {
                            "courseId": "_c_old_1",
                            "courseRoleId": "Student",
                            "created": "2025-02-01T00:00:00Z",
                            "course": {
                                "id": "_c_old_1",
                                "name": "Old Course 2025",
                                "courseId": "CS201",
                                "termId": "_term_2025_2",
                                "availability": {"available": "Yes"},
                            },
                        },
                    ]
                },
            )
        if req.url.path == "/learn/api/public/v1/terms/_term_2026_1":
            return httpx.Response(200, json={"id": "_term_2026_1", "name": "First Semester 2026/2027"})
        if req.url.path == "/learn/api/public/v1/terms/_term_2025_2":
            return httpx.Response(200, json={"id": "_term_2025_2", "name": "Second Semester 2024/2025"})
        return httpx.Response(404, json={})

    hub = Hub(settings, store, transport=httpx.MockTransport(handler))
    app = App(settings, hub, State(settings.state_file))
    try:
        current = await app.list_courses("uoh", None)
        assert current["scope"] == "current_semester"
        assert current["current_term"] == "First Semester 2026/2027"
        assert current["showing"] == 2
        assert current["total_courses"] == 3
        assert [c["course_id"] for c in current["courses"]] == ["_c_now_1", "_c_now_2"]
        assert "Second Semester 2024/2025" in current["past_terms"]

        full = await app.list_courses("uoh", None, include_all=True)
        assert full["scope"] == "all_semesters"
        assert full["showing"] == 3
    finally:
        await hub.aclose()


def test_summarize_docx_placeholders_detects_blanks_and_anchors(tmp_path: Path) -> None:
    from docx import Document

    from ostathly.materials.extract import summarize_docx_placeholders

    src = tmp_path / "report1.docx"
    doc = Document()
    tbl = doc.add_table(rows=3, cols=2)
    tbl.rows[0].cells[0].text = "Intern (المتدرب)"
    tbl.rows[0].cells[1].text = "____ /____ / 20____"
    tbl.rows[1].cells[0].text = "Site Supervisor (المشرف الميداني)"
    tbl.rows[1].cells[1].text = "[SUPERVISOR NAME]"
    tbl.rows[2].cells[0].text = "EMPLOYER STAMP (الختم الخاص بجهة التدريب)"
    tbl.rows[2].cells[1].text = ""
    doc.save(str(src))

    summary = summarize_docx_placeholders(src)
    assert "____ /____ / 20____" in summary["placeholders_found"]
    assert "[SUPERVISOR NAME]" in summary["placeholders_found"]
    assert any("STAMP" in a for a in summary["signature_and_stamp_anchors"])

