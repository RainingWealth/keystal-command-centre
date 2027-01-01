#!/usr/bin/env bash
# Prove the skill works on this machine: a new project, a short two-scene film, every check.
# Usage: scripts/smoke_test.sh [dest-dir] [--kokoro]     (default: a new temporary folder)
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="$(mktemp -d)/smoke-film"
case "${1:-}" in ""|--*) ;; *) DEST="$1"; shift ;; esac
"$HERE/bootstrap_project.sh" "$DEST" "$@"
cd "$DEST"
case " $* " in *" --kokoro "*) .venv/bin/python - <<'PY'
import json, pathlib
p = pathlib.Path("script/narration.json"); d = json.loads(p.read_text())
d["voice"] = {"engine": "kokoro", "name": "af_heart", "rate": 0.92}
p.write_text(json.dumps(d, indent=2, ensure_ascii=False))
PY
esac
scripts/build_all.sh --scenes s1,s6
echo "test film: $DEST/deliverables/explainer.mp4"
