"""Reviewed submit (AC-7.1..7.6), MCP manifest, and obsidian UI card checks."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
import respx
from mcp import Client
from mcp.client.extension import ClientExtension

from ostathly.config import Settings
from ostathly.hub import Hub
from ostathly.mcp_server import build_server
from ostathly.state import State

from . import fakebb


class AppsSupport(ClientExtension):
    identifier = "io.modelcontextprotocol/ui"

    def settings(self):
        return {"mimeTypes": ["text/html;profile=mcp-app"]}


@pytest.fixture
def router():
    with respx.mock(assert_all_called=False) as r:
        yield r


def server_for(settings, store):
    return build_server(settings=settings, hub=Hub(settings, store))


def _make_report(settings: Settings, name: str = "report.pdf") -> Path:
    root = settings.submit_roots[0]
    root.mkdir(parents=True, exist_ok=True)
    path = root / name
    path.write_bytes(b"%PDF-1.4 student report content")
    return path


FORBIDDEN_TOOL_WORDS = ("quiz", "test", "exam", "api_request", "http", "raw", "post_discussion", "auto_submit")


async def test_manifest_is_lean_and_compliant(settings, store):
    async with Client(server_for(settings, store)) as c:
        tools = (await c.list_tools()).tools
        prompts = (await c.list_prompts()).prompts
        resources = (await c.list_resources()).resources

    names = {t.name for t in tools}
    assert len(tools) == 15  # 14 model-visible + 1 app-only approve_submission
    assert len(prompts) == 0
    assert len(resources) == 2
    assert not any(w in n for n in names for w in FORBIDDEN_TOOL_WORDS)
    assert not ({"render_file", "edit_docx", "get_assignment_template", "delete_generated_file", "stage_file_for_submit"} & names)

    schema_bytes = len(json.dumps([t.model_dump(exclude_none=True) for t in tools], ensure_ascii=False).encode("utf-8"))
    assert schema_bytes < 18000, f"Tool schemas bloated: {schema_bytes} bytes"

    for t in tools:
        assert t.title and len(t.name) <= 64 and t.annotations is not None
    approve = next(t for t in tools if t.name == "approve_submission")
    assert approve.meta["ui"]["visibility"] == ["app"]


async def test_build_without_submit_has_no_submit_tools(settings, store):
    s = Settings(**{**settings.__dict__, "enable_submit": False})
    async with Client(build_server(settings=s, hub=Hub(s, store))) as c:
        names = {t.name for t in (await c.list_tools()).tools}
    assert not {"submit_attempt", "approve_submission"} & names


async def test_review_token_only_in_meta_and_approval_submits(settings, store, saved, router):
    seen = fakebb.install(router)
    report = _make_report(settings)
    async with Client(server_for(settings, store), extensions=[AppsSupport()]) as c:
        r = await c.call_tool(
            "submit_attempt",
            {
                "course_id": fakebb.COURSE,
                "item_id": "_a1",
                "file_path": str(report),
                "changes_summary": ["Stamped with EY seal", "Updated date to 30/07/2026"],
            },
        )
        assert not r.is_error, r.content[0].text
        assert r.structured_content["changes_applied"] == ["Stamped with EY seal", "Updated date to 30/07/2026"]
        token = r.meta["ostathly/review_token"]
        visible = r.content[0].text + json.dumps(r.structured_content)
        assert token not in visible  # the model-visible parts never carry the token
        assert seen["writes"] == []  # AC-7.1: preparing a review writes nothing
        bad = await c.call_tool("approve_submission", {"review_token": "forged", "reviewed_confirmed": True})
        assert bad.is_error and seen["writes"] == []
        unticked = await c.call_tool("approve_submission", {"review_token": token, "reviewed_confirmed": False})
        assert unticked.is_error and seen["writes"] == []
        # the unticked attempt does not burn the token; a real approval works once
        ok = await c.call_tool("approve_submission", {"review_token": token, "reviewed_confirmed": True})
        assert not ok.is_error, ok.content[0].text
        assert ok.structured_content["submitted"] is True
        assert ok.structured_content["status"] == "NEEDS_GRADING"
        assert ok.structured_content["receipt_id"] == "rcpt-1234"
        assert seen["writes"] == [
            ("POST", "/learn/api/v1/files"),
            ("POST", f"/learn/api/v1/courses/{fakebb.COURSE}/gradebook/columns/_c1/attempts"),
            ("PATCH", f"/learn/api/v1/courses/{fakebb.COURSE}/gradebook/attempts/_at9"),
            ("PATCH", f"/learn/api/v1/courses/{fakebb.COURSE}/gradebook/attempts/_at9"),
        ]
        _, _, attach_params, attach_body = seen["bodies"][2]
        assert "studentSubmissionFiles" in attach_body and "status" not in attach_body
        _, _, submit_params, submit_body = seen["bodies"][3]
        assert submit_params.get("saveBeforeSubmitAndPost") == "true"
        assert submit_body["status"] == "NEEDS_GRADING"
        assert submit_body["studentSubmissionFiles"][0]["id"] == "_af9"
        again = await c.call_tool("approve_submission", {"review_token": token, "reviewed_confirmed": True})
        assert again.is_error  # single use (AC-7.2)


async def test_ultra_aborts_before_submit_when_attach_has_errors(settings, store, saved, router):
    seen = fakebb.install(router, attach_has_errors=True)
    report = _make_report(settings)
    async with Client(server_for(settings, store), extensions=[AppsSupport()]) as c:
        r = await c.call_tool("submit_attempt", {"course_id": fakebb.COURSE, "item_id": "_a1", "file_path": str(report)})
        token = r.meta["ostathly/review_token"]
        out = await c.call_tool("approve_submission", {"review_token": token, "reviewed_confirmed": True})
        assert out.is_error
        assert len(seen["writes"]) == 3
        assert all((b or {}).get("status") != "NEEDS_GRADING" for _, _, _, b in seen["bodies"])


async def test_classic_course_uses_public_rest_submission_flow(settings, store, saved, router):
    seen = fakebb.install(router, ultra_status="Classic")
    report = _make_report(settings)
    async with Client(server_for(settings, store), extensions=[AppsSupport()]) as c:
        r = await c.call_tool("submit_attempt", {"course_id": fakebb.COURSE, "item_id": "_a1", "file_path": str(report)})
        token = r.meta["ostathly/review_token"]
        ok = await c.call_tool("approve_submission", {"review_token": token, "reviewed_confirmed": True})
        assert not ok.is_error, ok.content[0].text
        assert ok.structured_content["submitted"] is True and ok.structured_content["status"] == "NeedsGrading"
        assert seen["writes"] == [
            ("POST", "/learn/api/public/v1/uploads"),
            ("POST", f"/learn/api/public/v2/courses/{fakebb.COURSE}/gradebook/columns/_c1/attempts"),
            ("POST", f"/learn/api/public/v1/courses/{fakebb.COURSE}/gradebook/attempts/_at9/files"),
            ("PATCH", f"/learn/api/public/v2/courses/{fakebb.COURSE}/gradebook/columns/_c1/attempts/_at9"),
        ]


async def test_ultra_falls_back_to_public_rest_when_v1_files_missing(settings, store, saved, router):
    seen = fakebb.install(router, ultra_status="Ultra", ultra_files_status=404)
    report = _make_report(settings)
    async with Client(server_for(settings, store), extensions=[AppsSupport()]) as c:
        r = await c.call_tool("submit_attempt", {"course_id": fakebb.COURSE, "item_id": "_a1", "file_path": str(report)})
        token = r.meta["ostathly/review_token"]
        ok = await c.call_tool("approve_submission", {"review_token": token, "reviewed_confirmed": True})
        assert not ok.is_error, ok.content[0].text
        assert ok.structured_content["submitted"] is True
        assert seen["writes"][0] == ("POST", "/learn/api/v1/files")
        assert seen["writes"][1:] == [
            ("POST", "/learn/api/public/v1/uploads"),
            ("POST", f"/learn/api/public/v2/courses/{fakebb.COURSE}/gradebook/columns/_c1/attempts"),
            ("POST", f"/learn/api/public/v1/courses/{fakebb.COURSE}/gradebook/attempts/_at9/files"),
            ("PATCH", f"/learn/api/public/v2/courses/{fakebb.COURSE}/gradebook/columns/_c1/attempts/_at9"),
        ]


async def test_changed_file_invalidates_review(settings, store, saved, router):
    seen = fakebb.install(router)
    report = _make_report(settings)
    async with Client(server_for(settings, store), extensions=[AppsSupport()]) as c:
        r = await c.call_tool("submit_attempt", {"course_id": fakebb.COURSE, "item_id": "_a1", "file_path": str(report)})
        token = r.meta["ostathly/review_token"]
        with open(report, "ab") as fh:
            fh.write(b"tampered")
        # Tampering with the staged file is caught at approve time too; verify the staged copy hash guard works:
        staged_path = Path(State(settings.state_file).get_file(r.structured_content["file"]["file_id"])["path"])
        with open(staged_path, "ab") as fh:
            fh.write(b"tampered")
        out = await c.call_tool("approve_submission", {"review_token": token, "reviewed_confirmed": True})
        assert out.is_error and seen["writes"] == []


async def test_quiz_cannot_be_submitted(settings, store, saved, router):
    fakebb.install(router)
    report = _make_report(settings)
    async with Client(server_for(settings, store), extensions=[AppsSupport()]) as c:
        r = await c.call_tool("submit_attempt", {"course_id": fakebb.COURSE, "item_id": "_t1", "file_path": str(report)})
        assert r.is_error and r.structured_content["error"] == "blocked_content_type"


async def test_course_opt_out_via_state_and_cli(settings, store, saved, router):
    from ostathly.cli import main

    seen = fakebb.install(router)
    report = _make_report(settings)
    assert main(["submit-policy", fakebb.COURSE, "--disable"]) == 0
    async with Client(server_for(settings, store), extensions=[AppsSupport()]) as c:
        r = await c.call_tool("submit_attempt", {"course_id": fakebb.COURSE, "item_id": "_a1", "file_path": str(report)})
        assert r.is_error and r.structured_content["error"] == "submit_not_allowed"
        assert seen["writes"] == []
    assert main(["submit-policy", fakebb.COURSE, "--enable"]) == 0


async def test_submit_is_enabled_for_all_universities(settings, store, saved, router, monkeypatch):
    """Reviewed submit works for every Blackboard university (even before `verified: true`),
    while still enforcing human-only approval and zero writes until approved."""
    import dataclasses

    import ostathly.hub as hub_mod

    real_resolve = hub_mod.resolve
    monkeypatch.setattr(hub_mod, "resolve", lambda ref: dataclasses.replace(real_resolve(ref), verified=False))
    seen = fakebb.install(router)
    report = _make_report(settings)
    async with Client(server_for(settings, store), extensions=[AppsSupport()]) as c:
        who = await c.call_tool("whoami", {})
        assert who.structured_content["submit_enabled"] is True
        r = await c.call_tool("submit_attempt", {"course_id": fakebb.COURSE, "item_id": "_a1", "file_path": str(report)})
        assert not r.is_error, r.content[0].text
        assert seen["writes"] == []
        token = r.meta["ostathly/review_token"]
        ok = await c.call_tool("approve_submission", {"review_token": token, "reviewed_confirmed": True})
        assert not ok.is_error and ok.structured_content["submitted"] is True


async def test_uoh_submit_is_on_without_override(settings, store, saved, router):
    from ostathly.universities import resolve

    assert resolve("uoh").verified
    seen = fakebb.install(router)
    report = _make_report(settings)
    async with Client(server_for(settings, store), extensions=[AppsSupport()]) as c:
        who = await c.call_tool("whoami", {})
        assert who.structured_content["submit_enabled"] is True
        r = await c.call_tool("submit_attempt", {"course_id": fakebb.COURSE, "item_id": "_a1", "file_path": str(report)})
        assert not r.is_error, r.content[0].text
        assert seen["writes"] == []
        token = r.meta["ostathly/review_token"]
        ok = await c.call_tool("approve_submission", {"review_token": token, "reviewed_confirmed": True})
        assert not ok.is_error and ok.structured_content["submitted"] is True


async def test_client_without_widgets_gets_local_page_and_cannot_approve(settings, store, saved, router, monkeypatch):
    seen = fakebb.install(router)
    opened = []
    import ostathly.review_page as rp

    async def fake_open(self, token):
        opened.append(token)

    monkeypatch.setattr(rp.ReviewPage, "open", fake_open)
    report = _make_report(settings)
    async with Client(server_for(settings, store)) as c:  # no Apps support advertised
        r = await c.call_tool("submit_attempt", {"course_id": fakebb.COURSE, "item_id": "_a1", "file_path": str(report)})
        assert not r.is_error
        assert opened and opened[0] not in r.content[0].text and not (r.meta or {}).get("ostathly/review_token")
        out = await c.call_tool("approve_submission", {"review_token": opened[0], "reviewed_confirmed": True})
        assert out.is_error and seen["writes"] == []


def test_ui_cards_bundle_thmanyah_font_and_university_logos():
    from ostathly import review_page, ui

    for name in ("submit_review.html", "deadlines.html"):
        html = ui.load(name)
        assert "/*STYLE*/" not in html and "/*BRIDGE*/" not in html and "/*FONTS*/" not in html and "/*UNI_LOGOS*/" not in html
        assert '@font-face{font-family:"Thmanyah Sans"' in html
        assert "data:font/woff2;base64," in html
        assert "—" not in html  # zero em dashes across all UI cards
        assert "const OST_UNI_LOGOS =" in html
        assert '"uoh":"data:image/webp;base64,' in html
        assert '"ksu":"data:image/webp;base64,' in html
        assert ".uni-logo img" in html
        assert "brightness(0) invert(1)" in html
        assert len(html.encode("utf-8")) < 2 * 1024 * 1024  # well under 10 MiB MCP Apps cap

    assert "—" not in review_page.PAGE
    assert "changes_applied" in ui.load("submit_review.html")
    assert ui.university_logo_data_uri("uoh") is not None
    assert ui.university_logo_data_uri("unknown_uni_xyz") is None

    from ostathly.session.login_helper import _consent_html
    from ostathly.universities import resolve

    consent = _consent_html(resolve("qu"), ["BbRouter", "JSESSIONID"])
    assert "Thmanyah Sans" in consent
    assert "data:image/webp;base64," in consent
    assert 'id="allow"' in consent and 'id="cancel"' in consent
    assert "—" not in consent and "BbRouter" in consent
