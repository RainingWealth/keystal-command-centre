#!/usr/bin/env python3
"""Generate the narration, speed it up without changing its pitch, and time every word.

Usage:  python scripts/generate_voice.py [--scenes s1,s6] [--speed 1.25]

Reads script/narration.json. `voice.engine` is "edge" (Microsoft Edge neural voices, needs network and sends the
script to Microsoft) or "kokoro" (Kokoro-82M, runs on this machine; install with setup_env.sh --kokoro).
Writes:
  public/audio/vo/<scene>.wav     24 kHz mono, trimmed, already at the delivery speed
  script/voice_timings.json       word timings in milliseconds (scene-local, at the delivery speed)

The speed-up happens here, before the timeline is built, so animation, captions and music are made for the
faster voice. Speeding up the finished film instead would drop frames and rush the picture.

Another provider: add a synth_* function returning (float32 mono at 24 kHz, [(token, start_s, end_s), ...]).
"""
import argparse
import asyncio
import json
import os
import re
import subprocess
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
SR = 24000


def norm(w):
    return re.sub(r"[^a-z0-9]", "", w.lower())


def ffmpeg_audio(data, args, raw_in):
    """Pipe audio bytes through ffmpeg; returns float32 mono at SR."""
    src = ["-f", "f32le", "-ar", str(SR), "-ac", "1"] if raw_in else []
    cmd = ["ffmpeg", "-v", "error", *src, "-i", "pipe:0", *args, "-f", "f32le", "-ar", str(SR), "-ac", "1", "pipe:1"]
    return np.frombuffer(subprocess.run(cmd, input=data, capture_output=True, check=True).stdout, dtype="<f4").copy()


def synth_edge(text, voice, pronounce):
    import edge_tts
    import edge_tts.communicate as ec

    if os.environ.get("SSL_CERT_FILE"):  # edge-tts pins its own CA list; honour the system's (proxies), verification stays on
        import ssl

        ec._SSL_CTX = ssl.create_default_context(cafile=os.environ["SSL_CERT_FILE"])
    for word, respelling in pronounce.items():
        text = re.sub(rf"\b{re.escape(word)}\b", respelling, text)

    async def go():
        mp3, toks = bytearray(), []
        c = edge_tts.Communicate(text, voice["name"], rate=voice.get("rate", "+0%"), pitch=voice.get("pitch", "+0Hz"), boundary="WordBoundary",
                                 proxy=os.environ.get("HTTPS_PROXY") or os.environ.get("https_proxy"))  # edge-tts ignores it otherwise
        async for ch in c.stream():
            if ch["type"] == "audio":
                mp3.extend(ch["data"])
            elif ch["type"] == "WordBoundary":
                toks.append((ch["text"], ch["offset"] / 1e7, (ch["offset"] + ch["duration"]) / 1e7))
        return bytes(mp3), toks

    last = None
    for attempt in range(3):
        try:
            mp3, toks = asyncio.run(go())
            if mp3 and toks:
                return ffmpeg_audio(mp3, [], raw_in=False), toks
        except Exception as e:  # network hiccup: try again
            last = e
    raise SystemExit(f"Edge voice failed: {last}\nNeeds access to speech.platform.bing.com. Or set voice.engine to \"kokoro\".")


_pipe = None


def synth_kokoro(text, voice, pronounce):
    global _pipe
    from kokoro import KPipeline

    _pipe = _pipe or KPipeline(lang_code=voice.get("lang", "a"))
    for word, phonemes in pronounce.items():  # Kokoro's inline form: [Keyman](/kˈiːmˌæn/)
        text = re.sub(rf"\b{re.escape(word)}\b", f"[{word}](/{phonemes}/)", text)
    chunks, toks, offset = [], [], 0.0
    for res in _pipe(text, voice=voice["name"], speed=voice.get("rate", 1.0), split_pattern=r"\n+"):
        audio = res.audio.detach().cpu().numpy().astype(np.float32).reshape(-1)
        for t in res.tokens or []:
            if getattr(t, "start_ts", None) is not None and getattr(t, "end_ts", None) is not None:
                toks.append((t.text, t.start_ts + offset, t.end_ts + offset))
        chunks.append(audio)
        offset += len(audio) / SR
    return np.concatenate(chunks), toks


def align(tokens, spoken, sid):
    """Engine tokens split words differently ("buy-sell", "doesn't"), so match on the running letters, not on tokens."""
    letters, starts, ends = "", [], []
    for text, a, b in tokens:
        t = norm(text)
        for k in range(len(t)):
            letters += t[k]
            starts.append(a + (b - a) * k / len(t))
            ends.append(a + (b - a) * (k + 1) / len(t))
    want = "".join(norm(w) for w in spoken)
    if letters != want:
        raise SystemExit(f"[{sid}] the voice did not return the script's words.\n script: {want}\n voice:  {letters}\n"
                         "Spell numbers and symbols as words in `text` and avoid stand-alone dashes.")
    out, i = [], 0
    for w in spoken:
        n = len(norm(w))
        if not n:
            raise SystemExit(f"[{sid}] {w!r} in `text` has nothing to say; remove it.")
        out.append((starts[i], ends[i + n - 1]))
        i += n
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scenes", help="comma-separated scene ids: make a short test film from these only")
    ap.add_argument("--speed", type=float, help="overrides `speed` in narration.json")
    args = ap.parse_args()

    spec = json.loads((ROOT / "script/narration.json").read_text())
    voice, speed = spec["voice"], args.speed or spec["speed"]
    if not 0.5 <= speed <= 2:
        raise SystemExit("speed must be between 0.5 and 2")
    scenes = spec["scenes"]
    if args.scenes:
        ids = args.scenes.split(",")
        unknown = set(ids) - {s["id"] for s in scenes}
        if unknown:
            raise SystemExit(f"unknown scene ids: {sorted(unknown)}")
        scenes = [s for s in scenes if s["id"] in ids]
    synth = {"edge": synth_edge, "kokoro": synth_kokoro}[voice["engine"]]
    out_dir = ROOT / "public/audio/vo"
    out_dir.mkdir(parents=True, exist_ok=True)

    result = {"voice": voice, "speed": speed, "partial": len(scenes) < len(spec["scenes"]), "scenes": {}}
    for sc in scenes:
        spoken, display = sc["text"].split(), sc["display"].split()
        if len(spoken) != len(display):
            raise SystemExit(f"[{sc['id']}] `text` has {len(spoken)} words but `display` has {len(display)}; captions need one for one.")
        audio, toks = synth(sc["text"], voice, spec.get("pronounce", {}))
        if spec.get("pronounce") and voice["engine"] == "edge":
            back = {norm(v): k for k, v in spec["pronounce"].items()}
            toks = [(back.get(norm(t), t), a, b) for t, a, b in toks]
        words = align(toks, spoken, sc["id"])

        # trim silence: keep 40 ms before and 150 ms after the speech
        idx = np.where(np.abs(audio) > 0.012)[0]
        head, tail = max(0, int(idx[0]) - int(0.04 * SR)), min(len(audio), int(idx[-1]) + int(0.15 * SR))
        audio = audio[head:tail]
        # tempo only: atempo leaves the pitch where it was
        audio = ffmpeg_audio(audio.astype("<f4").tobytes(), ["-af", f"atempo={speed}"], raw_in=True)
        ms = lambda t: max(0, round((t - head / SR) / speed * 1000))

        # same level for every scene (-20 dBFS RMS, peak at most 0.92)
        audio = audio * (0.1 / (float(np.sqrt(np.mean(audio**2))) or 1e-6))
        audio = audio * min(1.0, 0.92 / float(np.max(np.abs(audio))))

        sf.write(out_dir / f"{sc['id']}.wav", audio, SR, subtype="PCM_16")
        result["scenes"][sc["id"]] = {
            "durationMs": round(len(audio) / SR * 1000),
            "words": [
                {"spoken": s, "display": d, "startMs": ms(a), "endMs": max(ms(a) + 30, ms(b))}
                for (a, b), s, d in zip(words, spoken, display)
            ],
        }
        print(f"{sc['id']}: {len(audio) / SR:5.2f}s  {len(words)} words")

    (ROOT / "script/voice_timings.json").write_text(json.dumps(result, indent=1))
    total = sum(s["durationMs"] for s in result["scenes"].values()) / 1000
    print(f"total narration: {total:.1f}s at {speed}x  (voice={voice['name']})")


if __name__ == "__main__":
    main()
