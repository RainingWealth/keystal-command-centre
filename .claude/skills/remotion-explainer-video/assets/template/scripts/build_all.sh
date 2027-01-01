#!/usr/bin/env bash
# Voice -> timeline + srt -> music/SFX -> render -> loudness -> cover -> checks. Re-run after any script or scene change.
# Usage: scripts/build_all.sh [--scenes s1,s6] [--speed 1.25]   (flags go to generate_voice.py)
set -euo pipefail
cd "$(dirname "$0")/.."
PY="${PY:-.venv/bin/python}"
"$PY" scripts/generate_voice.py "$@"
"$PY" scripts/build_timeline.py
"$PY" scripts/generate_audio_assets.py
npm run typecheck
npm run render
./scripts/finalize.sh
node scripts/stills.mjs --cover
"$PY" scripts/export_voiceover.py
"$PY" scripts/qc.py
