# Pipeline

Run from the film's folder. `PY=.venv/bin/python`.

| Step | Command | Writes |
|---|---|---|
| voice | `$PY scripts/generate_voice.py [--scenes s1,s4] [--speed 1.25]` | `public/audio/vo/<id>.wav`, `script/voice_timings.json` |
| timeline | `$PY scripts/build_timeline.py` | `src/data/timeline.json`, `deliverables/explainer.srt` |
| music and effects | `$PY scripts/generate_audio_assets.py` | `public/audio/music/bed.mp3`, `public/audio/sfx/*.wav` |
| preview | `npm run studio` | localhost:3000 |
| stills | `node scripts/stills.mjs <outDir> 100,200 [scale] [--safe]` | `f0100.png`, ... |
| render | `npm run render` | `out/raw.mp4` |
| loudness | `scripts/finalize.sh` | `deliverables/explainer.mp4` |
| cover | `npm run cover` | `deliverables/cover.png` (no captions) |
| voice only | `$PY scripts/export_voiceover.py` | `deliverables/voiceover.wav` |
| checks | `$PY scripts/qc.py` | report; exit 0 passed, 1 failed, 2 transcript not checked |
| everything | `scripts/build_all.sh [--scenes ...] [--speed ...]` | all of the above |

`public/audio/`, `deliverables/`, `out/` and `script/voice_timings.json` are ignored by git. Commit a finished film only when the user wants it in the repo.

## `script/narration.json`

```jsonc
{
  "title": "...",
  "voice": { "engine": "edge", "name": "en-SG-WayneNeural", "rate": "-3%", "pitch": "-2Hz" },
  "speed": 1.25,                                   // tempo only, pitch unchanged; applied after the voice's own rate
  "layout": {
    "fps": 30,
    "leadFrames": { "s1": 6, "default": 8 },       // silence before the voice in each scene
    "tailFrames": { "s1": 20, "s4": 50, "s6": 120 }, // hold after the voice, one entry per scene, at least 20
    "minSeconds": 40, "maxSeconds": 60
  },
  "cover": { "scene": "s1", "cue": "who", "offset": 30 }, // the frame 30 frames after that word
  "pronounce": {},                                 // edge: {"Keyman": "Key man"}; kokoro: {"Keyman": "kˈiːmˌæn"}
  "spellingOk": ["bio"],                           // words the spelling check should accept
  "scenes": [{
    "id": "s1",
    "name": "Hook",                                // component in src/scenes, registered in ExplainerVideo.tsx
    "label": "THE QUESTION",                       // numbered automatically
    "accent": "orange",                            // orange | cobalt | teal | red
    "mood": "tense",                               // music: tense | tense2 | clear | gap | resolve
    "text": "spoken words",
    "display": "caption words",                    // same number of words as text
    "emphasis": ["words", "in", "accent", "colour"],
    "cues": { "passed": "passed", "notShares": ["shares", 1] } // word, or [word, zero-based occurrence]
  }]
}
```

`text` and `display` must split on spaces into the same number of words. No stand-alone dashes. Write `away...`, not `away ...`. Cue words match `display`, ignoring case and punctuation.

## `src/data/timeline.json`

Generated; never edit it. Scene `start`, `duration`, `voStart`, `voEnd` and word frames are absolute. `cues` are relative to the scene. `captionPages` are word ranges used by both the screen and the .srt.

## Sound

Each voice clip is levelled to -20 dBFS RMS. Music plays at 0.15 under the voice and 0.34 in the gaps (`AudioLayer.tsx`). `finalize.sh` normalises the mix to -14 LUFS in two passes and leaves the picture untouched.

## Another voice provider

Add a `synth_*` function in `generate_voice.py` that returns 24 kHz mono samples and `(token, start, end)` times, and register it in `main()`. Nothing downstream changes.
