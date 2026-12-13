"""v1.1: discussions, feedback, downloads, local-file submit guard, submit error mapping, CLI data commands."""

from __future__ import annotations

import json
import os

import httpx
import pytest
import respx
from mcp import Client

from ostathly.config import Settings
from ostathly.errors import InvalidInput, NotFound
from ostathly.files import check_submit_path, stage_local_file
from ostathly.hub import Hub
from ostathly.mcp_server import build_server
from ostathly.state import State
from ostathly.tools.app import App

from . import fakebb
from .test_submit_and_mcp import AppsSupport


@pytest.fixture
def router():
    with respx.mock(assert_all_called=False) as r:
        yield r


@pytest.fixture
def app(settings, store, saved):
    return App(settings=settings, hub=Hub(settings, store), state=State(settings.state_file))


# ------------------------------------------------------------------ discussions
async def test_discussion_hides_classmate_names(app, router):
    fakebb.install(router)
    listed = await app.list_discussions(None, fakebb.COURSE)
    assert listed["discussions"][0]["title"] == "Week 3 discussion"
    d = await app.get_discussion(None, fakebb.COURSE, "_disc1", True)
    assert d["prompt"] == "Discuss hashing."
    authors = [p["author"] for p in d["posts"]]
    assert authors == ["You", "Student 1", "Instructor"]
    assert d["posts"][2]["is_instructor"] is True
    assert d["posts"][0]["replies"][0]["author"] == "Student 1"
    assert "Ahmed" not in json.dumps({k: v for k, v in d.items() if k != "posts"}) + json.dumps([p["author"] for p in d["posts"]])
    assert "_77_1" not in json.dumps(d)  # no classmate ids either


# ------------------------------------------------------------------ feedback
async def test_feedback_with_rubric_comments(app, router):
    fakebb.install(router, graded_attempt=True)
    f = await app.get_assignment_feedback(None, fakebb.COURSE, None)
    titles = [a["title"] for a in f["assignments"]]
    assert titles == ["Assignment 1: Report"]  # quiz column never included
    att = f["assignments"][0]["attempts"][0]
    assert att["score"] == 90 and att["instructor_feedback"] == "Good structure"
    assert att["rubric_feedback"]["status"] == "available"
    assert att["rubric_feedback"]["criteria"][0] == {"criterion": "Structure", "level": "Excellent", "points": 30, "comment": "Clear sections"}
    assert att["files"] == [{"file_id": "_af1", "name": "annotated.pdf"}]


async def test_feedback_rubric_restricted_is_reported(app, router):
    fakebb.install(router, graded_attempt=True, rubric_status=403)
    f = await app.get_assignment_feedback(None, fakebb.COURSE, "_a1")
    assert f["assignments"][0]["attempts"][0]["rubric_feedback"]["status"] == "restricted"


async def test_feedback_for_quiz_is_blocked(app, router):
    fakebb.install(router, graded_attempt=True)
    with pytest.raises(Exception) as exc:
        await app.get_assignment_feedback(None, fakebb.COURSE, "_t1")
    assert exc.value.code == "blocked_content_type"


# ------------------------------------------------------------------ downloads
async def test_download_never_overwrites(app, router, settings):
    fakebb.install(router)
    a = await app.download_material(None, fakebb.COURSE, "_a1", None)
    b = await app.download_material(None, fakebb.COURSE, "_a1", "_att1")
    assert a["saved_to"].startswith(str(settings.downloads_dir / "CS210"))
    assert a["saved_to"].endswith("Report_Template.docx") and b["saved_to"].endswith("Report_Template (2).docx")
    assert os.path.getsize(a["saved_to"]) == a["size"] > 0


async def test_download_file_embedded_in_ultra_body(app, router, settings):
    # live UOH shape: Ultra documents carry their PDF as <a data-bbfile=...> in the body, not as an attachment
    fakebb.install(router)
    bbfile = '{&quot;linkName&quot;:&quot;Guide.pdf&quot;,&quot;mimeType&quot;:&quot;application/pdf&quot;}'
    body = (
        f'<p><a data-bbfile="{bbfile}" href="{fakebb.BASE}/bbcswebdav/pid-1-dt-content-rid-2_1/xid-2_1?sig=a&amp;t=1">Guide</a></p>'
        f'<a data-bbfile="{bbfile}" href="https://evil.example/bbcswebdav/x">elsewhere</a>'
    )
    router.get(f"{fakebb.API}/v1/courses/{fakebb.COURSE}/contents/_d1").mock(
        return_value=httpx.Response(200, json={**next(i for i in fakebb.CONTENTS if i["id"] == "_d1"), "body": body})
    )
    pdf = router.get(f"{fakebb.BASE}/bbcswebdav/pid-1-dt-content-rid-2_1/xid-2_1").mock(return_value=httpx.Response(200, content=b"%PDF-1.4 x"))
    listed = await app.list_materials(None, fakebb.COURSE, "_d1")
    assert [a["name"] for a in listed["attachments"]] == ["Guide.pdf"]  # the off-host link is dropped
    out = await app.download_material(None, fakebb.COURSE, "_d1", None)
    assert out["saved_to"].endswith("Guide.pdf") and pdf.calls.last.request.url.params["t"] == "1"


async def test_download_feedback_file(app, router, settings):
    fakebb.install(router, graded_attempt=True)
    out = await app.download_feedback_file(None, fakebb.COURSE, "_a1", "_at1", "_af1")
    assert out["saved_to"].endswith("annotated.pdf") and open(out["saved_to"], "rb").read().startswith(b"%PDF")


async def test_download_blocked_item(app, router):
    fakebb.install(router)
    with pytest.raises(Exception) as exc:
        await app.download_material(None, fakebb.COURSE, "_t1", None)
    assert exc.value.code == "blocked_content_type"


def test_unsafe_attachment_names_are_neutralized(settings):
    from ostathly.files import save_download

    out = save_download(settings, "../../etc", "../../.ssh/authorized_keys", b"x")
    assert out["saved_to"].startswith(str(settings.downloads_dir))
    assert "/.ssh/" not in out["saved_to"] and os.path.basename(out["saved_to"]) == "authorized_keys"


# ------------------------------------------------------------------ local file submit guard
@pytest.fixture
def roots(settings, tmp_path):
    docs = tmp_path / "Documents"
    docs.mkdir()
    return Settings(**{**settings.__dict__, "submit_roots": (docs,)}), docs


def test_stage_accepts_document(roots):
    s, docs = roots
    f = docs / "report.docx"
    f.write_bytes(b"PK fake docx")
    info = stage_local_file(s, State(s.state_file), str(f))
    assert info["original_path"] == str(f.resolve()) and info["size"] == 12


@pytest.mark.parametrize("case", ["hidden_dir", "hidden_file", "outside", "exe", "empty", "big", "symlink", "relative", "missing"])
def test_stage_rejects_unsafe(roots, tmp_path, case):
    s, docs = roots
    if case == "hidden_dir":
        (docs / ".ssh").mkdir()
        p = docs / ".ssh" / "id_rsa.txt"
        p.write_text("secret")
    elif case == "hidden_file":
        p = docs / ".env.txt"
        p.write_text("secret")
    elif case == "outside":
        p = tmp_path / "elsewhere.docx"
        p.write_text("x")
    elif case == "exe":
        p = docs / "tool.exe"
        p.write_text("x")
    elif case == "empty":
        p = docs / "empty.pdf"
        p.write_bytes(b"")
    elif case == "big":
        p = docs / "big.pdf"
        with open(p, "wb") as fh:
            fh.truncate(26 * 1024 * 1024)
    elif case == "symlink":
        target = tmp_path / "secret.pdf"
        target.write_text("x")
        p = docs / "link.pdf"
        p.symlink_to(target)
    elif case == "relative":
        p = "Documents/report.docx"
    else:
        p = docs / "nope.pdf"
    with pytest.raises((InvalidInput, NotFound)):
        check_submit_path(s, str(p))


# ------------------------------------------------------------------ submit error mapping + no retry
async def _staged_submit(c, docs):
    f = docs / "report.pdf"
    f.write_bytes(b"%PDF-1.4 report")
    r = await c.call_tool("submit_attempt", {"course_id": fakebb.COURSE, "item_id": "_a1", "file_path": str(f)})
    assert not r.is_error, r.content[0].text
    assert r.structured_content["file_path"] == str(f.resolve())  # the review shows the student's own path
    return r.meta["ostathly/review_token"]


@pytest.mark.parametrize(
    "error,code",
    [
        ((400, {"status": 400, "message": "Attempts cannot be created for assessments with non-presentation-only questions"}), "blocked_content_type"),
        ((403, {"status": 403, "code": "bb-rest-attempt-past-due-exception", "message": "past due"}), "submit_not_allowed"),
    ],
)
async def test_submit_errors_are_explained_and_not_retried(roots, store, saved, router, monkeypatch, error, code):
    monkeypatch.setenv("OSTATHLY_SUBMIT_UNVERIFIED", "1")
    s, docs = roots
    seen = fakebb.install(router, write_error=error)
    async with Client(build_server(settings=s, hub=Hub(s, store)), extensions=[AppsSupport()]) as c:
        token = await _staged_submit(c, docs)
        out = await c.call_tool("approve_submission", {"review_token": token, "reviewed_confirmed": True})
    assert out.is_error and out.structured_content["error"] == code
    attempts_posts = [p for m, p in seen["writes"] if p.endswith("/attempts")]
    assert len(attempts_posts) == 1  # no retry


async def test_session_expiry_mid_submit_is_not_retried(roots, store, saved, router, monkeypatch):
    monkeypatch.setenv("OSTATHLY_SUBMIT_UNVERIFIED", "1")
    s, docs = roots
    seen = fakebb.install(router, write_error=(401, {}))
    refreshed = []

    async def refresher(u, st, sto):
        refreshed.append(u.id)
        return saved

    async with Client(build_server(settings=s, hub=Hub(s, store, refresher=refresher)), extensions=[AppsSupport()]) as c:
        token = await _staged_submit(c, docs)
        out = await c.call_tool("approve_submission", {"review_token": token, "reviewed_confirmed": True})
    assert out.is_error and out.structured_content["error"] == "session_expired"
    assert len([p for m, p in seen["writes"] if p.endswith("/attempts")]) == 1
    assert refreshed == []  # writes never go through refresh-and-retry


async def test_consolidated_tools_in_manifest(settings, store):
    async with Client(build_server(settings=settings, hub=Hub(settings, store))) as c:
        names = {t.name for t in (await c.list_tools()).tools}
    assert names == {
        "whoami",
        "manage_university",
        "list_courses",
        "get_upcoming",
        "whats_new",
        "browse_course",
        "get_assignment_brief",
        "read_material",
        "download_file",
        "get_grades",
        "get_submissions",
        "get_course_updates",
        "get_discussions",
        "submit_attempt",
        "approve_submission",
    }
    assert not any("raw" in n or "api_request" in n for n in names)


# ------------------------------------------------------------------ CLI data commands
def test_cli_courses_and_upcoming(saved, router, capsys):
    from ostathly.cli import main

    fakebb.install(router)
    assert main(["courses", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["courses"][0]["code"] == "CS210"
    assert main(["upcoming", "--days", "7"]) == 0
    out = capsys.readouterr().out
    assert "Assignment 1: Report" in out and "Quiz 1" not in out
