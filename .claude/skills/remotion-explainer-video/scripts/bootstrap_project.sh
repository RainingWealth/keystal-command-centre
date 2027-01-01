#!/usr/bin/env bash
# Start a new film: copy the template and install what it needs.
# Usage: scripts/bootstrap_project.sh <dest-dir> [--kokoro]
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)"
DEST="${1:?destination directory}"; shift
[ -e "$DEST" ] && { echo "$DEST already exists"; exit 1; }
mkdir -p "$(dirname "$DEST")"
cp -r "$HERE/assets/template" "$DEST"
DEST="$(cd "$DEST" && pwd)"
mkdir -p "$DEST/public/assets" "$DEST/deliverables"
cd "$DEST"
npm ci --no-audit --no-fund --silent
[ -n "$(node scripts/browser.mjs --print)" ] || npx remotion browser ensure
"$HERE/scripts/setup_env.sh" "$DEST/.venv" "$@"
.venv/bin/python scripts/generate_grain.py
echo "ready: $DEST  (next: edit script/narration.json, then scripts/build_all.sh)"
