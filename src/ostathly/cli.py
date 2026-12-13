"""Command line: setup, login, status, probe, discover, universities, logout, submit-policy, data commands, mcp."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from .config import load_settings
from .errors import OstathlyError
from .session.store import SessionStore
from .universities import load_registry, resolve


def _print_json(data) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def cmd_universities(_args) -> int:
    for u in load_registry().values():
        mark = "✔" if u.verified else " "
        print(f"{mark} {u.id:9} {u.short:8} {u.base_url:45} {', '.join(u.methods):28} {u.name_en}")
    print("\n✔ = verified with a live login. Any other Blackboard URL also works: ostathly login https://<host>")
    return 0


def cmd_login(args) -> int:
    from .session.login_helper import interactive_login

    settings = load_settings()
    store = SessionStore(settings)
    university = resolve(args.university)
    record = asyncio.run(interactive_login(university, settings, store, timeout_s=args.timeout))
    print(f"Connected to {university.name_en} as {record.display_name or 'your account'}.")
    hint = record.bbrouter_info()
    if hint:
        print(f"Blackboard session hint: {hint}")
    return 0


def cmd_logout(args) -> int:
    settings = load_settings()
    store = SessionStore(settings)
    university = resolve(args.university)
    removed = store.delete(university.id)
    store.log_event(university.id, "disconnected")
    if args.purge:
        import shutil

        shutil.rmtree(settings.profiles_dir / university.id, ignore_errors=True)
    print(("Disconnected" if removed else "Was not connected to") + f" {university.id}." + (" Browser profile removed." if args.purge else ""))
    return 0


def cmd_status(args) -> int:
    from .hub import Hub

    settings = load_settings()
    store = SessionStore(settings)
    ids = [resolve(args.university).id] if args.university else store.connected()
    if not ids:
        print("No university connected. Run: ostathly login uoh")
        return 1
    rc = 0

    async def go():
        nonlocal rc
        hub = Hub(settings, store)
        try:
            for uid in ids:
                try:
                    view = await hub.verify(uid)
                    store.log_event(uid, "verified", **view.get("blackboard_session_hint", {}))
                    print(f"✔ {uid}: session valid (minted {view['minted_at']}, user {view['display_name']})")
                    if view.get("blackboard_session_hint"):
                        print(f"   session hint: {view['blackboard_session_hint']}")
                except OstathlyError as exc:
                    rc = 2
                    store.log_event(uid, "status_failed", error=exc.code)
                    print(f"✘ {uid}: {exc.code} - {exc.message}")
        finally:
            await hub.aclose()

    asyncio.run(go())
    if args.timeline:
        print("\nSession timeline (metadata only):")
        for ev in store.read_events(ids[0] if len(ids) == 1 else None, limit=50):
            print("  ", json.dumps(ev, ensure_ascii=False))
    return rc


def cmd_submit_policy(args) -> int:
    from .hub import Hub
    from .state import State

    settings = load_settings()
    hub = Hub(settings)
    uni = hub.pick_university(args.university)
    state = State(settings.state_file)
    enabled = not args.disable
    state.set_submit_enabled(uni.id, args.course_id, enabled)
    print(f"Submit {'enabled' if enabled else 'disabled'} for {uni.id} / {args.course_id}.")
    return 0


def cmd_probe(args) -> int:
    from .hub import Hub
    from .probe import run_probe

    settings = load_settings()
    hub = Hub(settings)

    async def go():
        try:
            return await run_probe(hub, args.university)
        finally:
            await hub.aclose()

    report = asyncio.run(go())
    out = Path(args.out)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {out.resolve()} (sanitized: no names, titles, ids or cookies).")
    return 0


def cmd_discover(args) -> int:
    from .discovery import discover

    _print_json(asyncio.run(discover(args.url)))
    return 0


# ---------------------------------------------------------------- read-only data commands
def _with_app(call):
    from .hub import Hub
    from .session.login_helper import silent_refresh
    from .state import State
    from .tools.app import App

    settings = load_settings()
    hub = Hub(settings, refresher=silent_refresh)
    app = App(settings=settings, hub=hub, state=State(settings.state_file))

    async def go():
        try:
            return await call(app)
        finally:
            await hub.aclose()

    return asyncio.run(go())


def _table(rows: list[list[str]]) -> None:
    if not rows:
        print("(nothing)")
        return
    widths = [min(max(len(str(r[i])) for r in rows), 48) for i in range(len(rows[0]))]
    for r in rows:
        print("  ".join(str(c)[:48].ljust(w) for c, w in zip(r, widths)))


def _emit(args, data, rows_fn) -> int:
    if args.json:
        _print_json(data)
    else:
        _table(rows_fn(data))
    return 0


def cmd_courses(args) -> int:
    data = _with_app(lambda app: app.list_courses(args.university, args.term))
    return _emit(args, data, lambda d: [["COURSE_ID", "CODE", "NAME", "TERM"]] + [[c["course_id"], c["code"], c["name"], c.get("term") or ""] for c in d["courses"]])


def cmd_upcoming(args) -> int:
    data = _with_app(lambda app: app.get_upcoming(args.university, args.days, None))
    return _emit(args, data, lambda d: [["DUE (RIYADH)", "COURSE", "TITLE", "STATUS"]] + [[i["due_riyadh"] or "", i["course_name"], i["title"], i["submission_status"]] for i in d["deadlines"]])


def cmd_new(args) -> int:
    data = _with_app(lambda app: app.whats_new(args.university, args.since, None))
    return _emit(args, data, lambda d: [["POSTED (RIYADH)", "KIND", "COURSE", "TITLE"]] + [[i.get("posted_riyadh") or "", i["kind"], i.get("course_name", ""), i["title"]] for i in d["items"]])


def cmd_grades(args) -> int:
    data = _with_app(lambda app: app.get_grades(args.university, args.course))
    return _emit(args, data, lambda d: [["COURSE_ID", "COLUMN", "GRADE", "OF"]] + [[c["course_id"], g["column"], g.get("display") or g.get("score") or "", g.get("possible") or ""] for c in d["courses"] for g in c["grades"]])


def cmd_announcements(args) -> int:
    data = _with_app(lambda app: app.get_announcements(args.university, args.course, args.since))
    return _emit(args, data, lambda d: [["POSTED (RIYADH)", "COURSE_ID", "TITLE"]] + [[a.get("posted_riyadh") or "", a["course_id"], a["title"]] for a in d["announcements"]])


def cmd_discussions(args) -> int:
    data = _with_app(lambda app: app.list_discussions(args.university, args.course))
    return _emit(args, data, lambda d: [["DISCUSSION_ID", "TITLE", "UPDATED (RIYADH)"]] + [[x["discussion_id"], x["title"], x.get("updated_riyadh") or ""] for x in d["discussions"]])


def cmd_download(args) -> int:
    data = _with_app(lambda app: app.download_material(args.university, args.course, args.item, args.attachment))
    if args.json:
        _print_json(data)
    else:
        print(f"Saved {data['name']} -> {data['saved_to']}")
    return 0


def _pick_university_interactive() -> str | None:
    """Prompt the student to choose their university id or paste a Blackboard URL."""
    unis = list(load_registry().values())
    featured = ["uoh", "qu", "ksu", "pnu", "iau", "seu", "kku"]
    ordered = [u for uid in featured for u in unis if u.id == uid] + [u for u in unis if u.id not in featured]
    print("\nPick your Saudi university (or paste your Blackboard URL):")
    for idx, u in enumerate(ordered[:10], start=1):
        badge = " ★" if u.id in featured else ""
        print(f"  {idx:2d}. {u.id:8} - {u.name_ar} ({u.name_en}){badge}")
    print("  Type a number (1-10), a university ID (e.g. kau, uqu, kfupm), a Blackboard URL, or press Enter to skip.")
    try:
        choice = input("University [uoh]: ").strip()
    except EOFError:
        return None
    if not choice:
        return None
    if choice.isdigit():
        num = int(choice)
        if 1 <= num <= min(10, len(ordered)):
            return ordered[num - 1].id
    return choice


def cmd_setup(args) -> int:
    from .setup_clients import ALL_CLIENTS, setup_all_clients

    selected = None
    if args.clients:
        selected = [c.strip() for c in args.clients.split(",") if c.strip()]
        invalid = [c for c in selected if c not in ALL_CLIENTS]
        if invalid:
            print(f"Unknown client(s): {', '.join(invalid)}. Valid: {', '.join(ALL_CLIENTS)}", file=sys.stderr)
            return 2

    results = setup_all_clients(
        clients=selected,
        force_all=args.all,
        dry_run=args.dry_run,
    )
    icons = {"added": "✔", "updated": "✔", "unchanged": "✔", "dry_run": "•", "skipped": "-", "error": "✘"}
    configured = 0
    errors = 0
    print("\nOstathly (أستاذلي) - Local AI Client Setup\n")
    for r in results:
        print(f"  {icons.get(r.status, '•')} {r.label:16} {r.detail}")
        if r.status in ("added", "updated", "unchanged", "dry_run"):
            configured += 1
        elif r.status == "error":
            errors += 1

    if configured == 0 and not args.dry_run:
        print("\n  No local MCP AI app was auto-detected.")
        print("  Run `ostathly setup --all` to write configs anyway, or point any MCP client to `ostathly mcp`.")

    if args.dry_run or args.no_login:
        return 1 if errors else 0

    uni = args.university
    if not uni and sys.stdin.isatty():
        uni = _pick_university_interactive()

    if uni:
        login_args = argparse.Namespace(university=uni, timeout=args.timeout)
        print(f"\nOpening {uni} Blackboard login window (your password is never saved)...")
        return cmd_login(login_args)

    print("\nNext step: connect your university Blackboard:")
    print("  ostathly login uoh    # or qu, ksu, pnu, iau, seu, kku, or any Blackboard URL")
    print("  Then restart your AI app and ask: «وش علي هالأسبوع؟» / \"What's due this week?\"")
    return 1 if errors else 0


def cmd_mcp(_args) -> int:
    from .mcp_server import run_stdio

    run_stdio()
    return 0


def build_parser(prog: str = "ostathly") -> argparse.ArgumentParser:
    from . import __version__

    p = argparse.ArgumentParser(
        prog=prog,
        description="Ostathly (أستاذلي): local-first open-source Blackboard MCP server for Saudi universities.",
    )
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("setup", help="auto-configure installed local AI apps (Claude, Antigravity, Gemini, Cursor, Codex) and sign in")
    s.add_argument("university", nargs="?", default=None, help="optional university id (uoh, qu, ksu, pnu, ...) or Blackboard URL to log in right away")
    s.add_argument("--clients", default=None, help="comma-separated list of clients: claude-desktop,claude-code,antigravity,gemini-cli,cursor,codex")
    s.add_argument("--all", action="store_true", help="write configs for all supported local clients even if not detected")
    s.add_argument("--no-login", action="store_true", help="wire AI clients only; skip Blackboard login prompt")
    s.add_argument("--dry-run", action="store_true", help="show what would change without editing files")
    s.add_argument("--timeout", type=int, default=600)
    s.set_defaults(fn=cmd_setup)
    s = sub.add_parser("universities", help="list known Saudi universities")
    s.set_defaults(fn=cmd_universities)
    s = sub.add_parser("login", help="log in on your university's own page (browser opens)")
    s.add_argument("university", help="id like uoh, or a Blackboard URL")
    s.add_argument("--timeout", type=int, default=600)
    s.set_defaults(fn=cmd_login)
    s = sub.add_parser("logout", help="delete the saved session")
    s.add_argument("university")
    s.add_argument("--purge", action="store_true", help="also delete the browser profile")
    s.set_defaults(fn=cmd_logout)
    s = sub.add_parser("status", help="check the saved session against Blackboard")
    s.add_argument("university", nargs="?")
    s.add_argument("--timeline", action="store_true", help="show the session lifetime log")
    s.set_defaults(fn=cmd_status)
    s = sub.add_parser("submit-policy", help="enable or disable submission review cards for a specific course")
    s.add_argument("course_id", help="Blackboard course_id")
    s.add_argument("--university", default=None)
    grp = s.add_mutually_exclusive_group(required=True)
    grp.add_argument("--enable", action="store_true", help="allow submit review cards for this course")
    grp.add_argument("--disable", action="store_true", help="block submit review cards for this course")
    s.set_defaults(fn=cmd_submit_policy)
    s = sub.add_parser("probe", help="write a sanitized API-shape report for this university")
    s.add_argument("university", nargs="?")
    s.add_argument("--out", default="probe-report.json")
    s.set_defaults(fn=cmd_probe)
    s = sub.add_parser("discover", help="detect login methods of a Blackboard site")
    s.add_argument("url")
    s.set_defaults(fn=cmd_discover)

    def data_cmd(name, fn, help_text, *extra):
        sp = sub.add_parser(name, help=help_text)
        for a, kw in extra:
            sp.add_argument(*a, **kw)
        sp.add_argument("--university", default=None)
        sp.add_argument("--json", action="store_true")
        sp.set_defaults(fn=fn)

    data_cmd("courses", cmd_courses, "list your courses", (("--term",), {"default": None}))
    data_cmd("upcoming", cmd_upcoming, "assignment deadlines (Riyadh time)", (("--days",), {"type": int, "default": 7}))
    data_cmd("new", cmd_new, "what's new since last check", (("--since",), {"default": None}))
    data_cmd("grades", cmd_grades, "your grades", (("course",), {"nargs": "?"}))
    data_cmd("announcements", cmd_announcements, "course announcements", (("course",), {"nargs": "?"}), (("--since",), {"default": None}))
    data_cmd("discussions", cmd_discussions, "discussions in a course", (("course",), {}))
    data_cmd("download", cmd_download, "save a course file to ~/Ostathly/Downloads", (("course",), {}), (("item",), {}), (("attachment",), {"nargs": "?"}))
    s = sub.add_parser("mcp", help="run the MCP server over stdio")
    s.set_defaults(fn=cmd_mcp)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.fn(args)
    except OstathlyError as exc:
        print(f"Error ({exc.code}): {exc.message}", file=sys.stderr)
        if exc.extra.get("action"):
            print(exc.extra["action"], file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
