#!/usr/bin/env bash
# Python tools for the voice, music and checks. Safe to run again.
# Usage: scripts/setup_env.sh [venv-dir] [--kokoro]     --kokoro adds the offline voice (about 1 GB)
set -euo pipefail
VENV=".venv"; KOKORO=0
for a in "$@"; do case "$a" in --kokoro) KOKORO=1 ;; *) VENV="$a" ;; esac; done
for tool in ffmpeg ffprobe node python3; do command -v "$tool" >/dev/null || { echo "missing: $tool (macOS: brew install ffmpeg node python)"; exit 1; }; done
[ -d "$VENV" ] || python3 -m venv "$VENV"
PIP="$VENV/bin/pip"
"$PIP" install -q --upgrade pip
"$PIP" install -q --only-binary=:all: numpy scipy soundfile edge-tts faster-whisper pyspellchecker num2words
if [ "$KOKORO" = 1 ]; then
  if ! command -v espeak-ng >/dev/null; then
    if command -v brew >/dev/null; then brew install espeak-ng
    else SUDO=""; [ "$(id -u)" -ne 0 ] && SUDO=sudo; $SUDO apt-get update -qq && $SUDO apt-get install -y -qq espeak-ng; fi
  fi
  # Linux: the CPU build of torch. Kokoro is pinned without its dependencies because pip otherwise backtracks to 0.2.x on Python 3.13.
  if [ "$(uname)" = Linux ]; then "$PIP" install -q torch --index-url https://download.pytorch.org/whl/cpu; else "$PIP" install -q torch; fi
  "$PIP" install -q --only-binary=:all: spacy loguru kokoro
  "$PIP" install -q --only-binary=:all: --no-deps kokoro==0.7.16
  "$VENV/bin/python" -c "import kokoro"
fi
"$VENV/bin/python" -c "import edge_tts, faster_whisper, num2words, scipy, soundfile, spellchecker; print('python tools ok')"
# Fetch the speech recogniser now (about 500 MB), so a blocked download shows here and not after the render.
HF_HUB_DISABLE_XET=1 "$VENV/bin/python" -c "from faster_whisper import WhisperModel; WhisperModel('small.en', device='cpu', compute_type='int8'); print('speech recogniser ok')" \
  || echo "WARNING: no speech recogniser (needs huggingface.co and the *.hf.co address it redirects to). qc.py cannot check the transcript."
