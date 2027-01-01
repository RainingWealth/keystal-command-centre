# Lessons and QC checklist

## Defects hit on the first pass, and the fix

| Symptom | Cause | Fix |
|---|---|---|
| "WHOGETS", "THEIR50%?" | negative letter-spacing collapses spaces | `wordSpacing: 0.1em` on HTML text, `wordSpacing="0.14em"` on SVG display text |
| left avatar halo cropped at the frame edge | camera push of 1.12 with an off-centre origin | max scale about 1.08, origin x near 600, no extra x drift; camera on the diagram only |
| headline sizes inconsistent / cropped | sized by eye | `fitText` per line, size = min across lines, width x 0.97 |
| labels sitting on a card border | card too short for title + icons + labels | give the tallest card 230+ px and put labels 30 px above the border |
| faint connector lines visible before their nodes | `FlowPath` track drawn at full length | pass `opacity` = the line's progress |
| captions with one orphan word | greedy line fill | balanced pagination: `n = ceil(chars/32)`, target `chars/n`, break near it, never past 32 |
| `fitText` measured the wrong font | first render before fonts loaded | `FontGate` that waits for `loadFont` promises via `useDelayRender` |
| whisper QC crashed with `metadata_errors` | PyAV 19 vs faster-whisper | pass a numpy array, not a path |
| wipe showed the old scene after the cut | bars staggered but not all covering on the cut frame | enter finishes at `b` for every bar, exits start at `b+1` |
| a word said wrongly ("Keyman" heard as "Keeman", "stall" as "stole") | the voice | `pronounce` in `narration.json`; check in the transcript |
| empty navy frames passed the black-frame check | navy is not black | `qc.py` measures how much is in the picture |
| correct words failed the transcript ("passed" heard as "pass") | `base.en` is weak on word endings at 1.25x | `small.en` |
| transcript "failed" on numbers and hyphens | Whisper writes "$1.2" and "15-minute" in pieces | `qc.py` rejoins them and compares spoken words |
| Edge voice fails behind a proxy | `edge-tts` ignores the proxy setting and pins its own CA list | `generate_voice.py` passes on `HTTPS_PROXY` and `SSL_CERT_FILE`; verification stays on |
| repo bloat | 10 MB WAV music | encode the bed to MP3 192k |

## Visual QC checklist (do it on frames from the final MP4)

1. Overview sheet every 72 frames: `ffmpeg -i out.mp4 -vf "select='not(mod(n\,72))',scale=270:-1,tile=8x4" sheet.png`.
2. Boundary sheet: frames `b-14, b-4, b+6, b+16` for every cut; no blank frame, no old scene after the bars lift, no flash.
3. Full-size stills of: each headline's final state, the climax frame, the end card.
4. Check every frame for: text touching an edge or border, overlapping labels, anything essential below y 1470 or right of x 970, headline overlapping the diagram, caption overlapping the footnote (footnote ends about 1290), unreadable contrast, missing icons, animation caught half-way on a held beat.
5. Sound with the picture muted: can a viewer follow the story from visuals plus captions alone?
6. The cover: readable at thumbnail size, no half-finished animation.

## Performance

About 1-2 minutes for 1,700 frames on 4 cores. `stills.mjs` takes 2-3 s a frame after one bundle.

## Honest limitations to state when delivering

The voice is synthetic and has been checked by transcript, not by ear; the music is ambient synthesis, not a composed track; icons are geometric, not illustrated; the user's compliance reviewer still has to approve the wording.
