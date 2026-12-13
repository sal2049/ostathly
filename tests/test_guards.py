"""Repo guards: no LLM SDKs (AC-1.6), plugin folders in sync with the skill source."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

import check_no_llm_deps as guard  # noqa: E402


def test_current_repo_is_clean():
    assert guard.main() == 0


def test_adding_an_llm_sdk_fails():
    text = (REPO / "pyproject.toml").read_text()
    for sdk in ("openai>=1", "anthropic", "langchain-openai==0.2", "litellm[proxy]"):
        bad = text.replace('dependencies = [\n', f'dependencies = [\n  "{sdk}",\n', 1)
        assert guard.check_pyproject(bad), sdk


def test_llm_import_detected(tmp_path):
    (tmp_path / "x.py").write_text("import anthropic\n")
    assert guard.check_sources(tmp_path)


def test_plugin_manifests_are_valid_and_synced():
    import json

    from ostathly import __version__

    paths = [
        REPO / "plugins" / "ostathly" / ".claude-plugin" / "plugin.json",
        REPO / "plugins" / "antigravity" / "ostathly" / "plugin.json",
        REPO / "plugins" / "mcpb" / "manifest.json",
    ]
    for p in paths:
        data = json.loads(p.read_text(encoding="utf-8"))
        assert data["version"] == __version__, p
        assert "BLACKBOARD-MCP" not in json.dumps(data), p
    mkt = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    assert [p["name"] for p in mkt["plugins"]] == ["ostathly"]


def test_no_secrets_or_session_files_tracked():
    out = subprocess.run(["git", "ls-files"], cwd=REPO, capture_output=True, text=True).stdout.split()
    assert not [f for f in out if f.endswith((".enc", ".har", "vault.key")) or "probe-report" in f]


def test_uoh_arabic_categories_from_live_probe():
    """The exact category titles the first live UOH probe returned."""
    from ostathly.blackboard.content_policy import classify, column_is_assignment, is_assignment_category

    link = {"contentHandler": {"id": "resource/x-bb-asmt-test-link"}}
    allowed = ["الواجب", "واجب منزلي", "عرض تقديمي", "Assignment", "  Homework "]
    other_work = ["مناقشة", "نشرة دورية متخصصة"]
    blocked = ["اختبار", "اختبار موجز", "الاستطلاع", "Test", "Quiz", "Survey", "", None, "شيء جديد"]
    for title in allowed:
        assert is_assignment_category(title), title
        assert classify(link, title).kind == "assignment", title
        assert column_is_assignment({}, title), title
    for title in other_work:
        assert not classify(link, title).allowed, title  # never submittable as an assessment
        assert column_is_assignment({}, title), title  # but their due dates still show
    for title in blocked:
        assert not classify(link, title).allowed, title
        assert not column_is_assignment({}, title), title


async def test_review_page_refuses_other_hosts_and_cross_site_posts():
    """The fallback review page on 127.0.0.1 accepts only its own host and same-origin posts."""
    import httpx

    from ostathly.errors import OstathlyError
    from ostathly.review_page import ReviewPage

    class NoReviews:
        def get(self, token):
            raise OstathlyError("This review has expired.", status=410)

        async def approve(self, token, reviewed_confirmed):
            raise AssertionError("must not be reached for a refused request")

    page = ReviewPage(NoReviews())
    page.port = 49152
    transport = httpx.ASGITransport(app=page.build_app())
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:49152") as c:
        ok = await c.get("/review/abc")
        assert ok.status_code == 410  # reached the handler: unknown token
        assert ok.headers["x-frame-options"] == "DENY"
        assert ok.headers["referrer-policy"] == "no-referrer"
        assert "frame-ancestors 'none'" in ok.headers["content-security-policy"]
        rebound = await c.get("/review/abc", headers={"host": "evil.example:49152"})
        assert rebound.status_code == 421
        cross = await c.post("/review/abc", data={"reviewed": "yes"}, headers={"origin": "https://evil.example"})
        assert cross.status_code == 403
        cross_null = await c.post("/review/abc", data={"reviewed": "yes"}, headers={"origin": "null"})
        assert cross_null.status_code == 403
        cross2 = await c.post("/review/abc", data={"reviewed": "yes"}, headers={"sec-fetch-site": "cross-site"})
        assert cross2.status_code == 403


def test_miscategorized_quiz_and_survey_titles_are_blocked():
    """Real UoH edge case: instructors sometimes file quizzes or surveys under 'الواجب' (Assignment)."""
    from ostathly.blackboard.content_policy import classify, column_is_assignment

    # Mis-categorized under Assignment category -> MUST be blocked
    assert not column_is_assignment({"name": "Course evaluation survey (استبيان المقرر)"}, "الواجب")
    assert not column_is_assignment({"name": "CSCE-363 Quiz-2"}, "الواجب")
    assert not column_is_assignment({"name": "MidTerm (25%)"}, "Assignment")
    survey_item = {"title": "Course evaluation survey (استبيان المقرر)", "contentHandler": {"id": "resource/x-bb-asmt-test-link"}}
    assert not classify(survey_item, "الواجب").allowed

    # Study files / discussions mentioning exams and CS assignments mentioning testing -> MUST remain allowed
    slides = {"title": "Midterm Review Slides", "contentHandler": {"id": "resource/x-bb-file"}}
    assert classify(slides, None).allowed
    cs_asgn = {"title": "Software Testing Report", "contentHandler": {"id": "resource/x-bb-asmt-test-link"}}
    assert classify(cs_asgn, "الواجب").allowed
    assert column_is_assignment({"name": "Software Testing Report"}, "الواجب")


def test_check_submit_path_blocks_outside_roots_without_existence_oracle(tmp_path):
    """Non-existent paths outside submit_roots must raise InvalidInput (allowed folders), not NotFound."""
    import pytest

    from ostathly.config import load_settings
    from ostathly.errors import InvalidInput
    from ostathly.files import check_submit_path

    allowed = tmp_path / "allowed"
    allowed.mkdir()
    settings = load_settings().__class__(**{**load_settings().__dict__, "submit_roots": (allowed,)})
    with pytest.raises(InvalidInput, match="only files inside these folders"):
        check_submit_path(settings, str(tmp_path / "nonexistent_outside_secret.txt"))


async def test_my_attempts_returns_empty_list_on_404():
    """Unattempted or survey gradebook columns returning 404 on /attempts must not crash feedback scans."""
    from ostathly.blackboard.api import BlackboardAPI
    from ostathly.errors import NotFound

    class FakeClient:
        async def get_json(self, path, params=None):
            raise NotFound("Not found on Blackboard.")

    api = BlackboardAPI(FakeClient(), "_1_1")
    assert await api.my_attempts("_c_1", "_col_1") == []
