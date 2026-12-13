#!/usr/bin/env bash
# Double-click this file on macOS to install Ostathly (أستاذلي) and connect your AI apps.
set -euo pipefail
clear
printf '\033[1mOstathly (أستاذلي) - One-Click macOS Setup\033[0m\n\n'
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$SCRIPT_DIR/install.sh" ]; then
  bash "$SCRIPT_DIR/install.sh"
else
  curl -fsSL https://raw.githubusercontent.com/sal2049/ostathly/main/scripts/install.sh | bash
fi
printf '\nDone! You can close this window now.\n'
read -r -p "Press Enter to close..."
