---
name: remotion-explainer-video
description: Make a finished vertical (9:16) narrated explainer or motion-graphics video with Remotion, from script to MP4 - AI voice, word-synced captions, animation timed to the narration, original music, cover image, .srt and automatic checks. Use whenever the user wants an explainer video, a TikTok, Reels, Shorts or LinkedIn video, an animated financial-education clip, or "turn this script into a video", including Keyman, buy-sell, succession, valuation, estate liquidity and business continuity topics, even if they never say Remotion.
---

# Explainer video

**The narration is the master clock.** Every animation beat is a `cue('word')` that resolves to a frame from the measured voice, so changing the script, voice or speed re-times the whole film.

## What is delivered

| | |
|---|---|
| Picture | 1080x1920, 30 fps, H.264 yuv420p BT.709 |
| Sound | AAC 48 kHz, -14 LUFS, true peak under -1 dBFS |
| Speed | narration at 1.25x with its pitch unchanged (`speed` in `narration.json`) |
| Files in `deliverables/` | `explainer.mp4`, `explainer.srt`, `cover.png`, `voiceover.wav` |
| Checked by | `scripts/qc.py`, including a transcript of the final mix against the script |

State these defaults and go. Ask only for what changes the content, in one message: audience, the one-sentence point, hook line for the first 2 seconds, call to action, every figure, and any wording that must stay or must not appear.

If the repo contains `videos/million-dollar-company/`, use that project for stories with illustrated characters and scenes. This skill is for diagram-led explainers.

## Workflow

Paths starting `scripts/` are in the film's folder unless marked (skill).

1. **Start.** (skill) `scripts/bootstrap_project.sh <dest>` copies the template and installs everything. The template is a finished six-scene buy-sell film: replace its content, keep its machinery. On a new machine run (skill) `scripts/smoke_test.sh` first; it makes a 15-second film and checks it.
2. **Script.** 5-7 scenes, one idea each: hook, problem, mechanism, gap, solution, call to action. Short sentences for the ear. Numbers as words in `text`, as digits in `display`. About 130 words makes 50 seconds. Read `references/compliance.md` for money, insurance or legal topics.
3. **`script/narration.json`.** Per scene: `text`, `display`, `emphasis`, `cues`, `accent`, `mood`. Also the voice, `speed`, length limits and `cover`. Schema: `references/pipeline.md`.
4. **Scenes.** One file each in `src/scenes/`, registered by name in `ExplainerVideo.tsx`. Follow `references/design-system.md` and read one finished scene first. Amounts go in `src/figures.ts` and nowhere else. The call to action's words are in `src/config.ts`.
5. **Voice and timeline.** `generate_voice.py`, then `build_timeline.py`. Too long or short: change words first, then `tailFrames`. Leave `speed` alone.
6. **Stills.** `node scripts/stills.mjs out/st 100,200,300 0.5 --safe` draws the safe zones. Fix the layout before rendering.
7. **Short test with sound.** `scripts/build_all.sh --scenes s1,s4` renders only those scenes. Show the user the hook and the key scene before the full film, unless they said to go straight through.
8. **Full film.** `scripts/build_all.sh` runs everything from voice to checks.
9. **Look at the MP4 itself.** Contact sheet, the frames around each cut, each headline and the cover: checklist in `references/lessons.md`. Fix, rebuild, check again. Deliver only when `qc.py` says ALL CHECKS PASSED. `INCOMPLETE` is not a pass.
10. **Deliver.** Send the MP4, cover and .srt. Say that the sound was checked by transcript and measurement and that nobody has listened to it, unless someone has.

## Rules

- Time everything to words, never to absolute frames, except decoration.
- Speed up the voice before the timeline is built. Never speed up the finished film: it drops frames and rushes the picture.
- The most important line gets its own beat: a 1.5-4 s hold, the only camera shake, the lowest hit.
- Captions: two lines at most. `build_timeline.py` cuts the pages once for both the screen and the .srt.
- Size headlines with `Headline` (it uses `fitText`), never by eye.
- The story must work with the sound off.
- Propose a disclaimer once where `compliance.md` calls for one; then the user decides. Do not add or remove disclaimers, contact details or claims on your own.
- No client names, client figures, keys or personal data in a film folder that will be committed. Check whether the repo is public.

## Voice

Default: `en-SG-WayneNeural`, a Singapore English male voice, through `edge-tts`. It is free, but it is an unofficial route to Microsoft's voice and sends the script to Microsoft. For paid ads, re-voice through Azure AI Speech or a person.

Offline alternative: bootstrap with `--kokoro` and set `"voice": {"engine": "kokoro", "name": "af_heart", "rate": 0.92}`. American accent, Apache-2.0.

A word said wrongly: add it to `pronounce` (a respelling for edge, phonemes for Kokoro).

## Needs

ffmpeg, Node 20+, Python 3.10+, and network access to npm, PyPI, `huggingface.co` plus the `*.hf.co` address it redirects to (speech recogniser for the transcript) and `speech.platform.bing.com` (default voice). Kokoro on Linux also needs `download.pytorch.org`. Without a Chromium headless shell on the machine, Remotion downloads one from `remotion.media`; `REMOTION_BROWSER` points it at another.

Remotion is free for individuals and companies of up to three people; larger ones need a licence (https://www.remotion.dev/license). Fonts are Inter (OFL). Music and sound effects are synthesised by the template, so nothing needs licensing.

## Files

- `assets/template/`: the working project
- `scripts/`: `bootstrap_project.sh`, `setup_env.sh`, `smoke_test.sh`
- `references/`: `pipeline.md` (commands, schemas), `design-system.md` (tokens, zones, components), `compliance.md`, `lessons.md` (defects, visual checklist), `case-study-buy-sell.md` (the example's storyboard)
