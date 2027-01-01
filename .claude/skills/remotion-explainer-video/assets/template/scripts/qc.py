#!/usr/bin/env python3
"""Check the finished files. Run it on what will be delivered, not on the raw render.

  python scripts/qc.py [deliverables/explainer.mp4] [--no-transcript]

Format, clean decode, length, loudness, frozen or empty picture, gaps in the sound, voice in every scene, captions,
cover, amounts, spelling, and a Whisper transcript of the final mix against the script (words and timing).
Exit code: 0 all passed, 1 something failed, 2 nothing failed but the transcript was not checked.
"""
import argparse
import difflib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument("mp4", nargs="?", default=str(ROOT / "deliverables/explainer.mp4"))
ap.add_argument("--no-transcript", action="store_true", help="skip Whisper (no model access); the result is then INCOMPLETE")
args = ap.parse_args()
mp4 = args.mp4
tl = json.loads((ROOT / "src/data/timeline.json").read_text())
spec = json.loads((ROOT / "script/narration.json").read_text())
fps = tl["fps"]
words = [w for s in tl["scenes"] for w in s["words"]]
fails = []


def check(ok, msg):
    print(("PASS  " if ok else "FAIL  ") + msg)
    if not ok:
        fails.append(msg)


def ffmpeg(*a, text=True):
    return subprocess.run(["ffmpeg", "-hide_banner", "-nostats", *a], capture_output=True, text=text)


# --- format
p = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", mp4], capture_output=True, text=True, check=True).stdout)
v = next(s for s in p["streams"] if s["codec_type"] == "video")
a = next(s for s in p["streams"] if s["codec_type"] == "audio")
dur, want = float(p["format"]["duration"]), tl["totalFrames"] / fps
check((v["codec_name"], v["pix_fmt"], v.get("color_space")) == ("h264", "yuv420p", "bt709"), f"video {v['codec_name']} {v['pix_fmt']} {v.get('color_space')}")
check((v["width"], v["height"], v["r_frame_rate"]) == (1080, 1920, "30/1"), f"{v['width']}x{v['height']} at {v['r_frame_rate']} fps")
check((a["codec_name"], a["sample_rate"]) == ("aac", "48000"), f"audio {a['codec_name']} {a['sample_rate']} Hz")
check(int(v["nb_frames"]) == tl["totalFrames"], f"{v['nb_frames']} frames (timeline has {tl['totalFrames']})")
check(abs(float(a["duration"]) - want) < 0.15, f"sound lasts as long as the picture ({float(a['duration']):.2f}s / {want:.2f}s)")
if tl["partial"]:
    print(f"INFO  short test film ({dur:.1f}s): the {tl['minSeconds']}-{tl['maxSeconds']}s length limit does not apply")
else:
    check(tl["minSeconds"] <= dur <= tl["maxSeconds"], f"length {dur:.1f}s within {tl['minSeconds']}-{tl['maxSeconds']}s")
r = ffmpeg("-v", "error", "-i", mp4, "-f", "null", "-")
check(r.returncode == 0 and not r.stderr.strip(), "decodes without errors")
print(f"INFO  file size {int(p['format']['size']) / 1e6:.1f} MB")

# --- loudness
r = ffmpeg("-i", mp4, "-vn", "-af", "ebur128=peak=true", "-f", "null", "-").stderr
lufs = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r)[-1])
tp = float(re.findall(r"Peak:\s+(-?[\d.]+) dBFS", r)[-1])
check(abs(lufs + 14) <= 1, f"loudness {lufs} LUFS (target -14, +/-1)")
check(tp <= -1, f"true peak {tp} dBFS (at most -1)")

# --- picture never stuck or empty
r = ffmpeg("-i", mp4, "-vf", "freezedetect=n=-60dB:d=1.2", "-an", "-f", "null", "-").stderr
freezes = re.findall(r"freeze_start: ([\d.]+)", r)
check(not freezes, "no picture frozen for more than 1.2s" + (f" (at {', '.join(freezes)})" if freezes else ""))
# blackdetect misses an empty navy frame, so measure how much is in the picture instead
raw = ffmpeg("-v", "error", "-i", mp4, "-vf", "fps=6,scale=108:192,format=gray", "-f", "rawvideo", "-", text=False).stdout
detail = np.frombuffer(raw, np.uint8).reshape(-1, 192 * 108).std(axis=1)
cuts = [s["start"] / fps for s in tl["scenes"]] + [want]  # the opening flash, the wipes and the closing fade are allowed
empty = [k / 6 for k, d in enumerate(detail) if d < 4 and all(abs(k / 6 - c) > 0.6 for c in cuts)]
check(not empty, "no empty frames outside the scene changes" + (f" (at {', '.join(f'{t:.1f}s' for t in empty)})" if empty else ""))

# --- sound
r = ffmpeg("-i", mp4, "-vn", "-af", "silencedetect=n=-50dB:d=0.5", "-f", "null", "-").stderr
gaps = [float(t) for t in re.findall(r"silence_start: ([\d.]+)", r) if float(t) < want - 1.5]
check(not gaps, "no silence longer than 0.5s before the ending" + (f" (at {gaps})" if gaps else ""))
for s in tl["scenes"]:
    r = ffmpeg("-ss", f"{s['voStart'] / fps:.2f}", "-to", f"{s['voEnd'] / fps:.2f}", "-i", mp4, "-vn", "-af", "volumedetect", "-f", "null", "-").stderr
    m = float(re.findall(r"mean_volume: (-?[\d.]+) dB", r)[0])
    check(m > -34, f"{s['id']} voice is there (mean {m} dB)")

# --- captions
pages = [(p, " ".join(w["text"] for w in words[p["from"]:p["to"]])) for p in tl["captionPages"]]
check([i for p, _ in pages for i in range(p["from"], p["to"])] == list(range(len(words))), f"captions cover all {len(words)} words in {len(pages)} pages")
check(all(len(t) <= 32 for _, t in pages), f"longest caption page {max(len(t) for _, t in pages)} characters (at most 32, two lines)")
check(all(x["end"] <= y["start"] for (x, _), (y, _) in zip(pages, pages[1:])), "caption pages never overlap")
short = [t for p, t in pages if (p["end"] - p["start"]) / fps < 0.4]
check(not short, "every caption page stays at least 0.4s" + (f": {short}" if short else ""))
srt = (ROOT / "deliverables/explainer.srt").read_text(encoding="utf-8").strip().split("\n\n")
check([c.split("\n", 2)[2] for c in srt] == [t for _, t in pages], "the .srt matches the captions on screen")

# --- cover
c = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(ROOT / "deliverables/cover.png")], capture_output=True, text=True).stdout.strip()
check(c == "1080,1920", f"cover image {c or 'missing'}")

# --- amounts: only src/figures.ts may hold them, and the captions may only use those
fig = {int(n.replace("_", "")) for n in re.findall(r":\s*([\d_]+),", (ROOT / "src/figures.ts").read_text())}
typed = [f"{f.name}: {m}" for f in (ROOT / "src").rglob("*.ts*") if f.name != "figures.ts" for m in re.findall(r"S\$\s?\d[\d,.]*", f.read_text())] if fig else []
check(not typed, "no amounts typed into scene code" + (f": {typed}" if typed else ""))
unit = {"million": 1e6, "k": 1e3, "m": 1e6}
said = [(m, round(float(n.replace(",", "")) * unit.get(u.lower(), 1))) for s in spec["scenes"] for m, n, u in re.findall(r"(S\$(\d[\d,]*(?:\.\d+)?)\s?(million|[mk]\b)?)", s["display"], re.I)]
check(all(n in fig for _, n in said), "amounts in the captions all come from figures.ts" + "".join(f"; {m} does not" for m, n in said if n not in fig))

# --- spelling of everything the viewer reads
from spellchecker import SpellChecker

sp = SpellChecker()
sp.word_frequency.load_words([w.lower() for w in spec.get("spellingOk", [])])
text = [s["display"] + " " + s["label"] for s in spec["scenes"]]
for f in [ROOT / "src/config.ts", *(ROOT / "src/scenes").glob("*.tsx")]:
    t = re.sub(r"(?m)//.*$|/\*.*?\*/", "", f.read_text())
    text += re.findall(r"\bt: '([^']*)'", t) + re.findall(r'\b(?:text|label)="([^"]*)"', t) + re.findall(r">\s*([A-Z][A-Za-z ,.'?!-]{2,}?)\s*<", t)
    if f.name == "config.ts":
        text += re.findall(r": '([^']*)'", t)
seen = {w.strip("'").lower() for t in text for w in re.findall(r"[A-Za-z']+", t)}
odd = sorted(w for w in sp.unknown(w for w in seen if len(w) > 2))
check(not odd, f"spelling ({len(seen)} words)" + (f": {odd}; fix them or add to spellingOk" if odd else ""))

# --- what a listener hears, against the script
if args.no_transcript:
    print("SKIP  transcript and caption timing NOT CHECKED")
else:
    os.environ.setdefault("HF_HUB_DISABLE_XET", "1")  # plain HTTPS download, works behind proxies
    from faster_whisper import WhisperModel
    from num2words import num2words

    def tokens(s):
        s = re.sub(r"(?<=\d),(?=\d)", "", s.lower().replace("’", "'").replace("'", "")).replace("%", " percent ")
        s = re.sub(r"\d+(?:\.\d+)?", lambda m: " " + num2words(float(m[0]) if "." in m[0] else int(m[0])) + " ", s)
        return [t for t in re.findall(r"[a-z]+", s) if t not in ("dollars", "and")]  # "$" is written, not heard

    audio = np.frombuffer(ffmpeg("-v", "error", "-i", mp4, "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-", text=False).stdout, dtype="<f4")
    model = WhisperModel("small.en", device="cpu", compute_type="int8")
    segs, _ = model.transcribe(audio, language="en", word_timestamps=True, condition_on_previous_text=False)
    joined = []  # Whisper splits "15-minute" and "1,500" into pieces; put them back before reading numbers
    for w in (w for sg in segs for w in sg.words):
        if joined and not w.word.startswith(" "):
            joined[-1][0] += w.word
        else:
            joined.append([w.word, w.start])
    heard = [(t, s) for w, s in joined for t in tokens(w)]
    ref = [(t, w["startFrame"] / fps, k == 0) for w in words for k, t in enumerate(tokens(w["spoken"]))]
    sm = difflib.SequenceMatcher(None, [x[0] for x in ref], [x[0] for x in heard], autojunk=False)
    wrong, off = 0, []
    for op, i0, i1, j0, j1 in sm.get_opcodes():
        if op == "equal":
            off += [abs(heard[j0 + k][1] - ref[i0 + k][1]) for k in range(i1 - i0) if ref[i0 + k][2]]
        else:
            wrong += max(i1 - i0, j1 - j0)
            print(f"INFO  script {' '.join(x[0] for x in ref[i0:i1])!r}, heard {' '.join(x[0] for x in heard[j0:j1])!r}")
    allowed = max(1, int(0.05 * len(ref)))  # 5%, but one misheard word never fails a short film
    check(wrong <= allowed, f"transcript: {wrong} of {len(ref)} words differ (at most {allowed})")
    check(bool(off) and sum(off) / len(off) < 0.22, f"captions are {sum(off) / max(1, len(off)) * 1000:.0f} ms from the voice on average (under 220)")

if fails:
    print(f"\nRESULT: {len(fails)} FAILED")
    sys.exit(1)
if args.no_transcript:
    print("\nRESULT: INCOMPLETE, transcript not checked")
    sys.exit(2)
print("\nRESULT: ALL CHECKS PASSED")
