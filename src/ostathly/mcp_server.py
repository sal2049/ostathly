"""Ostathly MCP server (stdio): lean 14-tool read + human-reviewed submit surface.

Hard lines:
- No quiz, test, or survey tools (excluded fail-closed).
- No generic Blackboard request tool and no embedded LLM calls.
- Blackboard writes happen ONLY through the human-approved submit flow
  (app-only `approve_submission` + single-use `_meta` token invisible to the model).
"""

from __future__ import annotations

import asyncio
import json
import sys
from contextlib import asynccontextmanager
from typing import Annotated, Any, Awaitable, Callable, Literal

from mcp.server.apps import Apps, client_supports_apps
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.context import Context
from mcp_types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field

from . import __version__, ui
from .config import Settings, load_settings
from .errors import OstathlyError, SubmitNotAllowed
from .guidance import SERVER_INSTRUCTIONS
from .hub import Hub
from .review_page import ReviewPage
from .session.login_helper import silent_refresh
from .state import State
from .tools.app import App

READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)
LOCAL_WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
LOCAL_DOWNLOAD = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=True)
SUBMIT_REVIEW = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=False, openWorldHint=True)
SUBMIT_APPROVE = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True)

UI_DEADLINES = "ui://ostathly/deadlines.html"
UI_SUBMIT = "ui://ostathly/submit-review.html"

UniParam = Annotated[str | None, Field(default=None, description="Optional university id (e.g. 'uoh', 'ksu'). Omit when only one university is connected.")]


def _result(data: dict[str, Any], *, meta: dict[str, Any] | None = None, error: bool = False) -> CallToolResult:
    kwargs: dict[str, Any] = {
        "content": [TextContent(text=json.dumps(data, ensure_ascii=False, default=str))],
        "structuredContent": data,
        "isError": error,
    }
    if meta:
        kwargs["_meta"] = meta
    return CallToolResult(**kwargs)


async def _guard(fn: Callable[[], Awaitable[dict[str, Any]]]) -> CallToolResult:
    try:
        return _result(await fn())
    except OstathlyError as exc:
        return _result(exc.to_payload(), error=True)


def build_server(settings: Settings | None = None, hub: Hub | None = None) -> MCPServer:
    settings = settings or load_settings()
    hub = hub or Hub(settings, refresher=silent_refresh)
    app = App(settings=settings, hub=hub, state=State(settings.state_file))
    review_page = ReviewPage(app.submissions)

    @asynccontextmanager
    async def lifespan(_server):
        task = asyncio.create_task(hub.keepalive_loop())
        try:
            yield {}
        finally:
            task.cancel()
            await review_page.aclose()
            await hub.aclose()

    apps = Apps()
    apps.add_html_resource(UI_DEADLINES, ui.load("deadlines.html"), title="Upcoming deadlines", prefers_border=False)
    apps.add_html_resource(UI_SUBMIT, ui.load("submit_review.html"), title="Submit review", prefers_border=False)

    # ----------------------------------------------------------------- MCP Apps tools
    @apps.tool(resource_uri=UI_DEADLINES, title="Upcoming deadlines", annotations=READ)
    async def get_upcoming(
        days: Annotated[int, Field(default=7, ge=1, le=90, description="Lookahead window in days (1-90).")] = 7,
        course_ids: Annotated[list[str] | None, Field(default=None, description="Optional list of course_ids to filter.")] = None,
        university: UniParam = None,
    ) -> CallToolResult:
        """Assignment deadlines in the next `days` days, soonest first, in Riyadh time with submission status. Quizzes and tests are excluded."""
        return await _guard(lambda: app.get_upcoming(university, days, course_ids))

    if settings.enable_submit:

        @apps.tool(resource_uri=UI_SUBMIT, title="Prepare submission for review", annotations=SUBMIT_REVIEW)
        async def submit_attempt(
            course_id: Annotated[str, Field(min_length=1, description="Blackboard course_id from list_courses.")],
            item_id: Annotated[str, Field(min_length=1, description="Assignment item_id from browse_course or get_submissions.")],
            file_path: Annotated[str, Field(min_length=1, description="Local path to the file inside ~/Ostathly, ~/Documents, ~/Desktop, or ~/Downloads.")],
            ctx: Context,
            changes_summary: Annotated[
                list[str] | None,
                Field(default=None, max_length=12, description="Optional short list of edits made to the file, shown to the student on the review card."),
            ] = None,
            university: UniParam = None,
        ) -> CallToolResult:
            """Validates a local file and opens an inline review card for the student. Makes NO write on Blackboard; only the student can press Submit."""
            try:
                review = await app.submissions.prepare_path(
                    university,
                    course_id,
                    item_id,
                    file_path,
                    changes_summary=changes_summary,
                )
            except OstathlyError as exc:
                return _result(exc.to_payload(), error=True)
            data = {**review.public(), "submitted": False, "status": "waiting_for_student_approval"}
            if client_supports_apps(ctx):
                data["next"] = "A review card is shown to the student. Only the student can press Submit."
                return _result(data, meta={"ostathly/review_token": review.nonce})
            await review_page.open(review.nonce)
            data["next"] = "A review page opened in the student's browser. Only the student can press Submit there."
            return _result(data)

        @apps.tool(resource_uri=UI_SUBMIT, visibility=["app"], title="Approve submission", annotations=SUBMIT_APPROVE)
        async def approve_submission(review_token: str, reviewed_confirmed: bool, ctx: Context) -> CallToolResult:
            """Called only by the review card when the student presses Submit."""
            if not client_supports_apps(ctx):
                return _result(SubmitNotAllowed("Approval happens only in the review card or review page.").to_payload(), error=True)
            return await _guard(lambda: app.submissions.approve(review_token, reviewed_confirmed=reviewed_confirmed))

    server = MCPServer(
        name="ostathly",
        title="Ostathly (أستاذلي)",
        version=__version__,
        instructions=SERVER_INSTRUCTIONS,
        extensions=[apps],
        lifespan=lifespan,
    )
    tool = server.tool

    # ----------------------------------------------------------------- session
    @tool(title="Who am I", annotations=READ)
    async def whoami(university: UniParam = None) -> CallToolResult:
        """Connected Saudi university, session status and times, Blackboard display name, and submit readiness."""
        return await _guard(lambda: app.whoami(university))

    @tool(title="Manage university connection", annotations=LOCAL_WRITE)
    async def manage_university(
        action: Annotated[Literal["connect", "disconnect", "list"], Field(description="'connect' opens local browser login, 'disconnect' deletes saved session, 'list' lists supported Saudi universities.")],
        university: Annotated[str | None, Field(default=None, description="University id (e.g. 'uoh', 'ksu') or Blackboard URL. Required for action='connect'.")] = None,
        query: Annotated[str | None, Field(default=None, description="Optional search filter when action='list'.")] = None,
    ) -> CallToolResult:
        """List supported Saudi universities, open the real Blackboard login window locally (passwords are never seen), or disconnect a saved session."""
        return await _guard(lambda: app.manage_university(action, university, query))

    # ----------------------------------------------------------------- courses & feeds
    @tool(title="List courses", annotations=READ)
    async def list_courses(
        term: Annotated[str | None, Field(default=None, description="Optional past term name from `past_terms`.")] = None,
        include_all: Annotated[bool, Field(default=False, description="Set true only when asked about past semesters.")] = False,
        university: UniParam = None,
    ) -> CallToolResult:
        """Student's Blackboard courses (`course_id`, name, code, term). Defaults to the active current semester and lists `past_terms`."""
        return await _guard(lambda: app.list_courses(university, term, include_all=include_all))

    @tool(title="What's new", annotations=READ)
    async def whats_new(
        since: Annotated[str | None, Field(default=None, description="Optional ISO timestamp; defaults to the previous call cursor.")] = None,
        course_ids: Annotated[list[str] | None, Field(default=None, description="Optional course_id filter.")] = None,
        university: UniParam = None,
    ) -> CallToolResult:
        """New announcements, assignments, and course items since `since` or the last check, with a cursor. Quizzes and tests are excluded."""
        return await _guard(lambda: app.whats_new(university, since, course_ids))

    @tool(title="Browse or search course", annotations=READ)
    async def browse_course(
        course_id: Annotated[str, Field(min_length=1, description="Blackboard course_id from list_courses.")],
        folder_id: Annotated[str | None, Field(default=None, description="Optional folder or item id to inspect its children and attached files.")] = None,
        query: Annotated[str | None, Field(default=None, description="Optional keyword to recursively search folders, slides, PDFs, templates, or assignments.")] = None,
        max_depth: Annotated[int, Field(default=3, ge=1, le=5, description="Max folder depth when searching with `query` (1-5).")] = 3,
        university: UniParam = None,
    ) -> CallToolResult:
        """Browse root course contents, open a folder/item (returns child items AND attachments), or recursively search by `query`. Quizzes and tests are excluded."""
        return await _guard(
            lambda: app.browse_course(university, course_id, folder_id=folder_id, query=query, max_depth=max_depth)
        )

    @tool(title="Assignment brief", annotations=READ)
    async def get_assignment_brief(
        course_id: Annotated[str, Field(min_length=1, description="Blackboard course_id.")],
        item_id: Annotated[str, Field(min_length=1, description="Assignment item_id.")],
        university: UniParam = None,
    ) -> CallToolResult:
        """Full assignment brief in one call: instructions, due date, points, attempts allowed, rubric, attachments, detected output format, and template hints."""
        return await _guard(lambda: app.get_assignment_brief(university, course_id, item_id))

    @tool(title="Read material", annotations=READ)
    async def read_material(
        course_id: Annotated[str, Field(min_length=1, description="Blackboard course_id.")],
        item_id: Annotated[str, Field(min_length=1, description="Content item_id.")],
        attachment_id: Annotated[str | None, Field(default=None, description="Optional attachment_id when the item has multiple files.")] = None,
        page_range: Annotated[str | None, Field(default=None, description="Optional PDF/PPTX page or slide range like '1-5' or '1,3,8'.")] = None,
        max_chars: Annotated[int, Field(default=32000, ge=2000, le=200000, description="Max extracted text size in bytes (default 32000).")] = 32000,
        university: UniParam = None,
    ) -> CallToolResult:
        """Extract text from a PDF, DOCX, PPTX, or text attachment (or item body) with page/slide references and pagination hints (`total_pages`, `next_page_range`)."""
        return await _guard(
            lambda: app.read_material(university, course_id, item_id, attachment_id, page_range, max_chars=max_chars)
        )

    @tool(title="Download course or attempt file", annotations=LOCAL_DOWNLOAD)
    async def download_file(
        course_id: Annotated[str, Field(min_length=1, description="Blackboard course_id.")],
        item_id: Annotated[str, Field(min_length=1, description="Content or assignment item_id.")],
        source: Annotated[Literal["material", "attempt"], Field(default="material", description="'material' for course slides/templates, 'attempt' for student's submitted or feedback files.")] = "material",
        attachment_id: Annotated[str | None, Field(default=None, description="Optional attachment_id when source='material'.")] = None,
        attempt_id: Annotated[str | None, Field(default=None, description="Optional attempt_id when source='attempt' (defaults to latest submitted attempt).")] = None,
        file_id: Annotated[str | None, Field(default=None, description="Optional file_id when source='attempt'.")] = None,
        university: UniParam = None,
    ) -> CallToolResult:
        """Download a course file (slides, PDF, template) or an assignment attempt/feedback file into ~/Ostathly/Downloads/. Never overwrites."""
        return await _guard(
            lambda: app.download_file(
                university,
                course_id,
                item_id,
                source=source,
                attachment_id=attachment_id,
                attempt_id=attempt_id,
                file_id=file_id,
            )
        )

    @tool(title="My grades", annotations=READ)
    async def get_grades(
        course_id: Annotated[str | None, Field(default=None, description="Optional course_id; omit for all active semester courses.")] = None,
        university: UniParam = None,
    ) -> CallToolResult:
        """Overview of the student's grades and instructor comments across active courses or one specific course."""
        return await _guard(lambda: app.get_grades(university, course_id))

    @tool(title="Submissions, uploaded files & rubric feedback", annotations=READ)
    async def get_submissions(
        course_id: Annotated[str, Field(min_length=1, description="Blackboard course_id.")],
        item_id: Annotated[str | None, Field(default=None, description="Optional assignment item_id; omit to list all assignments in the course.")] = None,
        include_rubric: Annotated[bool, Field(default=False, description="Set true to include per-criterion rubric feedback.")] = False,
        only_submitted: Annotated[bool, Field(default=False, description="Set true to return only assignments with submitted attempts.")] = False,
        university: UniParam = None,
    ) -> CallToolResult:
        """Student's assignment attempts, uploaded files (`attempt_id`, `file_id`, `name`), scores, instructor comments, and optional rubric feedback."""
        return await _guard(
            lambda: app.get_submissions(
                university, course_id, item_id, include_rubric=include_rubric, only_submitted=only_submitted
            )
        )

    @tool(title="Course announcements, calendar, attendance, messages & info", annotations=READ)
    async def get_course_updates(
        kind: Annotated[Literal["announcements", "calendar", "attendance", "messages", "info"], Field(description="Type of data to fetch: 'announcements', 'calendar', 'attendance', 'messages', or 'info' (instructors & groups).")],
        course_id: Annotated[str | None, Field(default=None, description="Optional course_id filter (required when kind='info').")] = None,
        days: Annotated[int, Field(default=14, ge=1, le=90, description="Lookahead days when kind='calendar' (1-90).")] = 14,
        since: Annotated[str | None, Field(default=None, description="Optional ISO timestamp filter when kind='announcements'.")] = None,
        university: UniParam = None,
    ) -> CallToolResult:
        """Fetch course announcements, upcoming calendar events, attendance/absence records, Ultra inbox messages, or course info (instructors & groups)."""
        return await _guard(
            lambda: app.get_course_updates(university, kind, course_id=course_id, days=days, since=since)
        )

    @tool(title="Course discussions", annotations=READ)
    async def get_discussions(
        course_id: Annotated[str, Field(min_length=1, description="Blackboard course_id.")],
        discussion_id: Annotated[str | None, Field(default=None, description="Omit to list all discussions; pass an id to read its prompt, posts, and replies.")] = None,
        include_replies: Annotated[bool, Field(default=True, description="Whether to include replies when reading a specific discussion.")] = True,
        university: UniParam = None,
    ) -> CallToolResult:
        """List Ultra discussions in a course, or read one discussion's posts and replies (classmates anonymized as 'Student N', instructor flagged)."""
        return await _guard(lambda: app.get_discussions(university, course_id, discussion_id, include_replies))

    server._ostathly_app = app  # for tests
    return server


def run_stdio() -> None:
    server = build_server()
    print(f"ostathly MCP server ({server.name} v{__version__}) on stdio", file=sys.stderr)
    server.run("stdio")
