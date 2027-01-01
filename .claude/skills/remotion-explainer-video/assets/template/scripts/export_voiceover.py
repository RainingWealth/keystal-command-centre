#!/usr/bin/env python3
"""Voice only, placed on the film's timeline -> deliverables/voiceover.wav (24 kHz mono)."""
import json
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
t = json.loads((ROOT / "src/data/timeline.json").read_text())
SR = 24000
out = np.zeros(round(t["totalFrames"] / t["fps"] * SR), dtype=np.float32)
for s in t["scenes"]:
    x, sr = sf.read(ROOT / "public" / s["voFile"], dtype="float32")
    assert sr == SR, (s["id"], sr)
    i = round(s["voStart"] / t["fps"] * SR)
    out[i : i + len(x)] += x[: len(out) - i]
sf.write(ROOT / "deliverables/voiceover.wav", out, SR, subtype="PCM_16")
print("wrote deliverables/voiceover.wav")
