#!/usr/bin/env bash
# Put Ostathly inside Claude Desktop on this Mac, check it really starts, and restart Claude Desktop.
#
#   bash scripts/connect_desktop.sh [university]  # do everything (e.g. uoh, qu, ksu, pnu)
#   bash scripts/connect_desktop.sh --no-restart  # don't quit/reopen Claude Desktop
#   bash scripts/connect_desktop.sh --dry-run     # show the steps, change nothing
#
# Run it from the ostathly folder, after scripts/mac_setup.sh has installed ostathly.
set -euo pipefail

DRY=0; RESTART=1; UNI=""
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY=1 ;;
    --no-restart) RESTART=0 ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    -*) echo "Unknown option: $arg (try --help)"; exit 2 ;;
    *) UNI="$arg" ;;
  esac
done

REPO="$(cd "$(dirname "$0")/.." && pwd)"
say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
ok()   { printf '  ✔ %s\n' "$*"; }
run()  { printf '  $ %s\n' "$*"; if [ "$DRY" = 0 ]; then "$@"; fi; }
fail() { printf '\n  ✘ %s\n' "$*" >&2; exit 1; }

if [ "$(uname -s)" != "Darwin" ] && [ "${MAC_SETUP_FORCE:-0}" != "1" ]; then
  fail "This script is for macOS."
fi
export PATH="$HOME/.local/bin:$PATH"
BIN="$(command -v ostathly 2>/dev/null || true)"
[ -n "$BIN" ] || [ "$DRY" = 1 ] || fail "ostathly isn't installed yet. Run: bash scripts/mac_setup.sh"
BIN="${BIN:-$HOME/.local/bin/ostathly}"
CFG="$HOME/Library/Application Support/Claude/claude_desktop_config.json"

say "1/5  Latest version"
if [ "$DRY" = 0 ]; then
  if git -C "$REPO" pull --ff-only -q; then ok "Up to date ($(git -C "$REPO" log -1 --format=%h))"
  else echo "  Couldn't update (no network, or local changes). Carrying on with the version you have."; fi
else run git -C "$REPO" pull --ff-only; fi

say "2/5  Ostathly in Claude Desktop's settings"
if [ "$DRY" = 0 ]; then python3 "$REPO/scripts/merge_desktop_config.py" "$CFG" "$BIN" || exit 1
else printf '  would add "ostathly": %s mcp  →  %s\n' "$BIN" "$CFG"; fi

say "3/5  Starting the server the way Claude Desktop does"
PY="$(uv tool dir 2>/dev/null)/ostathly/bin/python"
if [ "$DRY" = 0 ]; then
  [ -x "$PY" ] || fail "Can't find ostathly's Python at $PY. Run: bash scripts/mac_setup.sh"
  "$PY" "$REPO/scripts/mcp_selftest.py" "$BIN" mcp || fail "Send Claude the lines above; Claude Desktop would show the same error."
else run "$PY" "$REPO/scripts/mcp_selftest.py" "$BIN" mcp; fi

say "4/5  Your Blackboard session"
if [ "$DRY" = 0 ]; then
  if [ -n "$UNI" ]; then
    if ostathly status "$UNI" >/dev/null 2>&1; then ok "Logged in to $UNI"
    else
      echo "  Your $UNI session needs login. A browser window opens: log in as usual."
      ostathly login "$UNI" || fail "Login didn't finish. Run: ostathly login $UNI"
    fi
  elif ostathly status >/dev/null 2>&1; then
    ok "Blackboard session active"
  else
    echo "  No active Blackboard session yet. Run: ostathly login <university-id> (e.g. uoh, qu, ksu, pnu)"
    echo "  Or re-run this script with your university id: bash scripts/connect_desktop.sh <id>"
  fi
else
  if [ -n "$UNI" ]; then run ostathly status "$UNI"; else run ostathly status; fi
fi

say "5/5  Restarting Claude Desktop"
if [ "$RESTART" = 0 ]; then
  echo "  Skipped (--no-restart). Quit Claude Desktop with ⌘Q and open it again."
elif [ "$DRY" = 1 ]; then
  echo "  would quit Claude Desktop and open it again"
else
  echo "  Claude Desktop closes and reopens in 5 seconds. Your chats are kept."
  sleep 5
  osascript -e 'quit app "Claude"' >/dev/null 2>&1 || true
  for _ in 1 2 3 4 5 6 7 8 9 10; do pgrep -xq Claude || break; sleep 1; done
  open -a Claude && ok "Claude Desktop reopened"
fi

say "Done. In Claude Desktop, try:"
cat <<'EOF'
  «وش علي هالأسبوع؟»          what's due this week
  «وش الجديد في مقرراتي؟»      what's new in my courses
  «اقرأ لي وصف واجب Assignment Proposal»

  The first time, macOS may ask if "ostathly" can use the Keychain: choose Always Allow.
  If Claude says it has no Ostathly tools, send Claude the end of this log:
    tail -40 ~/Library/Logs/Claude/mcp-server-ostathly.log
EOF
