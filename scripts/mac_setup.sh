#!/usr/bin/env bash
# One-command setup for Ostathly on macOS from a local clone.
#
#   bash scripts/mac_setup.sh              # install and wire up installed AI clients
#   bash scripts/mac_setup.sh --dry-run    # print every step, change nothing
#   bash scripts/mac_setup.sh --no-desktop # skip AI client config
set -euo pipefail

DRY=0; DESKTOP=1
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY=1 ;;
    --no-desktop) DESKTOP=0 ;;
    -h|--help) sed -n '2,6p' "$0"; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)"; exit 2 ;;
  esac
done

REPO="$(cd "$(dirname "$0")/.." && pwd)"
say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
ok()   { printf '  ✔ %s\n' "$*"; }
run()  { printf '  $ %s\n' "$*"; if [ "$DRY" = 0 ]; then "$@"; fi; }
fail() { printf '\n  ✘ %s\n' "$*" >&2; exit 1; }

if [ "$(uname -s)" != "Darwin" ] && [ "${MAC_SETUP_FORCE:-0}" != "1" ]; then
  fail "This script is for macOS. On other systems run: ostathly setup"
fi
[ -f "$REPO/pyproject.toml" ] && [ -d "$REPO/src/ostathly" ] || fail "Run this from the ostathly repository folder."

say "1/4  Checking uv"
if ! command -v uv >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    run brew install uv
  else
    run sh -c "curl -LsSf https://astral.sh/uv/install.sh | sh"
  fi
fi
ok "uv ready"

say "2/4  Installing ostathly"
run uv tool install --python 3.12 --force -e "$REPO"
if [ "$DRY" = 0 ]; then
  export PATH="$HOME/.local/bin:$PATH"
  command -v ostathly >/dev/null 2>&1 || fail "ostathly didn't land on your PATH. Run: uv tool update-shell, then open a new Terminal."
  ostathly universities | grep -q "uoh" || fail "ostathly is installed but didn't list universities."
  ok "ostathly works ($(command -v ostathly))"
fi

say "3/4  Browser for the login window"
if [ -d "/Applications/Google Chrome.app" ] || [ -d "/Applications/Microsoft Edge.app" ]; then
  ok "Google Chrome or Microsoft Edge found; the login window uses it"
else
  run "$(uv tool dir)/ostathly/bin/python" -m playwright install chromium
fi

say "4/4  Wiring installed AI apps"
if [ "$DESKTOP" = 0 ]; then
  echo "  Skipped (--no-desktop)."
elif [ "$DRY" = 1 ]; then
  run ostathly setup --dry-run --no-login
else
  ostathly setup --no-login
fi

say "Done. Next:"
cat <<'EOF'
  1. ostathly login uoh      # browser opens on your university's Blackboard login page
  2. ostathly status         # confirm session is active
  3. Restart your AI app and ask: «وش علي هالأسبوع؟» / "What's due this week?"
EOF
