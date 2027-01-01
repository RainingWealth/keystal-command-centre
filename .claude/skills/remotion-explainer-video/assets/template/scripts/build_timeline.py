#!/usr/bin/env python3
"""Turn voice_timings.json + narration.json into src/data/timeline.json and the .srt.

The timeline is the single source of truth for scene length, voice position, caption pages and animation cues.
Re-voicing the script and re-running this file re-syncs everything (scenes read cues via useCues()).
"""
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAX_CHARS = 32  # one caption page: at most two lines at 58 px inside 860 px


def norm(w):
    return re.sub(r"[^a-z0-9]", "", w.lower())


def find_cue(words, ref, where):
    target, occ = (ref, 0) if isinstance(ref, str) else ref
    hits = [w for w in words if norm(w["text"]) == norm(target)]
    if len(hits) <= occ:
        sys.exit(f"{where}: word {target!r} #{occ} not found")
    return hits[occ]["startFrame"]


def paginate(words):
    """Word ranges [from, to) for one scene: split at sentence ends, then into pages of balanced length."""
    sentences, cur = [], []
    for i, w in enumerate(words):
        cur.append(i)
        if re.search(r"[.?!]+$", w["text"]):
            sentences.append(cur)
            cur = []
    if cur:
        sentences.append(cur)
    pages = []
    for s in sentences:
        length = len(" ".join(words[i]["text"] for i in s))
        n = math.ceil(length / MAX_CHARS)
        target, made, page, size = length / n, 0, [], 0
        for i in s:
            w = words[i]["text"]
            add = size + 1 + len(w) if page else len(w)
            last = made >= n - 1
            after_comma = bool(page) and words[page[-1]]["text"][-1] in ",:"
            if page and (add > MAX_CHARS or (not last and (add > target + 4 or (after_comma and size >= 14 and add > target - 2)))):
                pages.append((page[0], page[-1] + 1))
                made += 1
                page, size = [], 0
            size = size + 1 + len(w) if page else len(w)
            page.append(i)
        pages.append((page[0], page[-1] + 1))
    return pages


def srt_time(frame, fps):
    ms = round(frame / fps * 1000)
    return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"


def main():
    spec = json.loads((ROOT / "script/narration.json").read_text())
    voice = json.loads((ROOT / "script/voice_timings.json").read_text())
    lay = spec["layout"]
    fps = lay["fps"]
    f = lambda ms: round(ms * fps / 1000)

    scenes, cursor, all_words, pages = [], 0, [], []
    for sc in spec["scenes"]:
        if sc["id"] not in voice["scenes"]:  # short test film made with --scenes
            continue
        v = voice["scenes"][sc["id"]]
        if [w["spoken"] for w in v["words"]] != sc["text"].split():
            sys.exit(f"[{sc['id']}] the script changed after the voice was made; run generate_voice.py again")
        lead = lay["leadFrames"].get(sc["id"], lay["leadFrames"]["default"])
        vo_frames = math.ceil(v["durationMs"] * fps / 1000)
        dur = lead + vo_frames + lay["tailFrames"][sc["id"]]
        vo_start = cursor + lead
        emph = {norm(e) for e in sc["emphasis"]}
        words = [
            {
                "i": len(all_words) + i,
                "text": w["display"],
                "spoken": w["spoken"],
                "startFrame": vo_start + f(w["startMs"]),
                "endFrame": vo_start + f(w["endMs"]),
                "emphasis": norm(w["display"]) in emph,
            }
            for i, w in enumerate(v["words"])
        ]
        pages += [(a + len(all_words), b + len(all_words)) for a, b in paginate(words)]
        all_words += words
        scenes.append(
            {
                "id": sc["id"],
                "name": sc["name"],
                "label": sc["label"],
                "accent": sc["accent"],
                "mood": sc["mood"],
                "start": cursor,
                "duration": dur,
                "voStart": vo_start,
                "voFrames": vo_frames,
                "voEnd": vo_start + vo_frames,
                "voFile": f"audio/vo/{sc['id']}.wav",
                "words": words,
                # scene-relative frames
                "cues": {name: find_cue(words, ref, f"[{sc['id']}] cue {name!r}") - cursor for name, ref in sc["cues"].items()},
            }
        )
        cursor += dur

    caption_pages = []
    for k, (a, b) in enumerate(pages):
        end = all_words[b - 1]["endFrame"] + 9
        if k + 1 < len(pages):
            end = min(end, all_words[pages[k + 1][0]]["startFrame"] - 3)
        caption_pages.append({"from": a, "to": b, "start": max(0, all_words[a]["startFrame"] - 3), "end": end})

    cov = spec["cover"]
    sc = next((s for s in scenes if s["id"] == cov["scene"]), scenes[0])
    if sc["id"] == cov["scene"] and cov["cue"] not in sc["cues"]:
        sys.exit(f"cover: scene {cov['scene']} has no cue {cov['cue']!r}")
    at = sc["cues"][cov["cue"]] + cov["offset"] if sc["id"] == cov["scene"] else sc["duration"] // 2
    cover = sc["start"] + min(at, sc["duration"] - 1)

    secs = cursor / fps
    timeline = {
        "fps": fps, "width": 1080, "height": 1920, "totalFrames": cursor, "coverFrame": cover,
        "partial": voice["partial"], "speed": voice["speed"], "minSeconds": lay["minSeconds"], "maxSeconds": lay["maxSeconds"],
        "scenes": scenes, "captionPages": caption_pages,
    }
    out = ROOT / "src/data/timeline.json"
    out.write_text(json.dumps(timeline, indent=1, ensure_ascii=False) + "\n")

    srt = ROOT / "deliverables/explainer.srt"
    srt.parent.mkdir(exist_ok=True)
    srt.write_text("\n".join(
        f"{k}\n{srt_time(p['start'], fps)} --> {srt_time(p['end'], fps)}\n{' '.join(w['text'] for w in all_words[p['from']:p['to']])}\n"
        for k, p in enumerate(caption_pages, 1)
    ), encoding="utf-8")

    print(f"total {cursor} frames = {secs:.2f}s, {len(caption_pages)} caption pages, cover at frame {cover}")
    for s in scenes:
        print(f"  {s['id']}  start {s['start'] / fps:6.2f}s  dur {s['duration'] / fps:5.2f}s  voice {s['voStart'] / fps:6.2f}-{s['voEnd'] / fps:6.2f}s")
    if not voice["partial"] and not lay["minSeconds"] <= secs <= lay["maxSeconds"]:
        sys.exit(f"{secs:.1f}s is outside {lay['minSeconds']}-{lay['maxSeconds']}s. Trim or add words, change layout.tailFrames, or change the limits.")


if __name__ == "__main__":
    main()
