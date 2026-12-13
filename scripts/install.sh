#!/usr/bin/env bash
# Ostathly (أستاذلي) - One-step local installer for macOS & Linux.
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/sal2049/ostathly/main/scripts/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/sal2049/ostathly/main/scripts/install.sh | bash -s -- uoh
#   curl -fsSL https://raw.githubusercontent.com/sal2049/ostathly/main/scripts/install.sh | bash -s -- --no-login
#
# Installs uv (if missing), ostathly, Playwright Chromium (only if Chrome/Edge missing),
# auto-configures every installed AI app (Claude Desktop, Claude Code, Antigravity,
# Gemini CLI, Cursor, Codex CLI), and connects your university Blackboard.
set -euo pipefail

REPO_URL="${OSTATHLY_REPO_URL:-https://github.com/sal2049/ostathly.git}"
REF="${OSTATHLY_REF:-main}"

say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
ok()   { printf '  ✔ %s\n' "$*"; }
warn() { printf '  ! %s\n' "$*"; }
fail() { printf '\n  ✘ %s\n' "$*" >&2; exit 1; }

export PATH="$HOME/.local/bin:$HOME/.cargo/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"

say "Ostathly (أستاذلي) - 1-Step Local Setup"

# 1. Ensure uv is installed
say "1/4  Checking uv"
if ! command -v uv >/dev/null 2>&1; then
  echo "  Installing uv (fast Python tool manager)..."
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi
command -v uv >/dev/null 2>&1 || fail "uv was installed but is not on PATH. Open a new Terminal and re-run."
ok "uv ready ($(command -v uv))"

# 2. Install ostathly
say "2/4  Installing ostathly"
PKG_SPEC="ostathly @ git+${REPO_URL}@${REF}"
uv tool install --python 3.12 --force "$PKG_SPEC"
uv tool update-shell >/dev/null 2>&1 || true
command -v ostathly >/dev/null 2>&1 || fail "ostathly did not land on PATH. Open a new Terminal and run: ostathly setup"
ok "ostathly installed ($(command -v ostathly))"

# 3. Ensure browser is available for university Blackboard sign-in
say "3/4  Checking login browser"
HAS_BROWSER=0
if [ "$(uname -s)" = "Darwin" ]; then
  if [ -d "/Applications/Google Chrome.app" ] || [ -d "/Applications/Microsoft Edge.app" ]; then
    HAS_BROWSER=1
  fi
elif command -v google-chrome >/dev/null 2>&1 || command -v chromium >/dev/null 2>&1 || command -v microsoft-edge >/dev/null 2>&1; then
  HAS_BROWSER=1
fi

if [ "$HAS_BROWSER" = 1 ]; then
  ok "Chrome/Edge detected; login window will use it"
else
  echo "  Installing Playwright Chromium for the Blackboard sign-in window..."
  "$(uv tool dir)/ostathly/bin/python" -m playwright install chromium
  ok "Playwright Chromium installed"
fi

# 4. Auto-configure all installed AI clients & connect Blackboard
say "4/4  Connecting your AI apps & university"
if [ -t 0 ]; then
  ostathly setup "$@"
elif [ -r /dev/tty ]; then
  ostathly setup "$@" </dev/tty
else
  ostathly setup --no-login "$@"
fi
