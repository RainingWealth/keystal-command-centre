# Keystal Pulse design system (MASTER)

The single source of truth for the Pulse page. Every colour, size, radius and timing in `template.html` comes from this file. Nothing else is allowed.

## Theses (validated by Ray, 29 Nov 2026)

**Visual thesis.** A dark ink-navy money instrument for one adviser's day, read on the iPhone morning and night:
- **Colour, 60/30/10.** Navy is the ground (60%), with slightly raised navy cells in Apple inset-grouped lists. Mint (30%) carries the numbers that matter: the hero figure, tile values, the selected business segment and the lead bars. Hot pink #FF3D8B is a strict 10% accent: only the primary button, with a navy label, and the single "Needs you" marker.
- **Type.** The system face (SF Pro), with one large proportional figure per view and tabular figures only in columns.
- **Layout.** Dense 4px spacing with 44px rows and 10px corners. Cells are flat, the header is the one translucent navy material, and nothing glows.

**Interaction thesis.** Fast and quiet:
- Feedback lands on pointer-down within 100ms (scale .97).
- The segmented thumb and the sheet move on a critically damped spring curve (damping 1.0, response 0.3s).
- Sheets are native `<dialog>` elements, opened and closed by tap, Escape or the backdrop.
- Nothing drags, counts up, reveals on scroll, moves in parallax, loops, pulses, glows or blobs.
- Reduced motion turns every movement into a 150ms cross-fade.

**Allowed patterns.** Only these:
- the dark navy ground
- system-ui type with tabular figures in columns
- inset-grouped lists with inset hairlines
- one translucent header
- thin segmented bars
- a real "Updated" time and source icons
- one pink marker dot that reports a real, non-empty "Needs you"

**Removed as reflexes.** None of these may come back:
- numbered nav keys
- pulsing dots
- a Georgia serif with gold
- middle-dot runs
- the U+2014 dash in copy
- invented figures
- neon glow
- glass on anything but the header
- web fonts

Design-system search (`ui-ux-pro-max`, dials: variance 3, motion 2, density 8) gave this result:
- **Kept:** dark mode as the default, dense dashboard spacing, visible focus states, and checks at 375, 768, 1024 and 1440px.
- **Dropped:** the Lora and Raleway fonts (the thesis names the system face), the green accent (the thesis names pink), GSAP scroll reveals (forbidden), and 900-weight oversized display type (reflex).

## Colour tokens

| Token | Hex | Contrast on #141A2E | Use |
|---|---|---|---|
| `--navy` | #141A2E | | page ground (60%) |
| `--navy-2` | #1E2642 | | cells, tiles, sheet |
| `--navy-3` | #283153 | | segmented track, pressed cell |
| `--mint` | #98E2C6 | 11.53:1 (9.94:1 on cells) | hero figure, tile values, title, selected segment fill, bars (30%) |
| `--on-mint` | #141A2E | 11.53:1 on mint | label on mint fills |
| `--text` | #F2F6F8 | 15.87:1 | body |
| `--text-2` | #B4BDD0 | 9.15:1 | secondary |
| `--text-3` | #8D97AE | 5.89:1 (5.08:1 on cells) | labels, captions |
| `--pink` | #FF3D8B | 5.17:1 | primary button fill, one marker (10%) |
| `--on-pink` | #141A2E | 5.17:1 on pink | primary button label (never white: 3.34:1) |
| `--hair` | rgba(242,246,248,.08) | | inset separators |
| `--lead-1` | #2F7A63 | 3.36:1 | lead bar: new (outstanding) |
| `--lead-2` | #5DB89A | | lead bar: contacted |
| `--lead-3` | #98E2C6 | | lead bar: potential |
| `--dead` | #4A5370 | 2.27:1 | lead bar: dead (counts always printed beside it) |
| `--focus` | #98E2C6 | | 2px focus ring, 2px offset |

The lead ramp (dim to bright) passed `validate_palette.js --ordinal --mode dark`. Pink text never sits on cells (4.46:1); pink is a fill or a dot only.

## Type (system-ui, `-apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", Arial, sans-serif`)

| Role | Size/line | Weight | Tracking | Colour |
|---|---|---|---|---|
| Large title | 34/41 | 700 | -0.4px | mint |
| Hero figure | 56/60 | 600 | -0.02em, proportional figures | mint |
| Hero empty state | 28/34 | 600 | -0.3px | mint |
| Tile value | 28/32 | 600 | -0.3px | mint |
| Headline | 17/22 | 600 | -0.2px | text |
| Body | 17/22 | 400 | 0 | text |
| Subhead | 15/20 | 400 | 0 | text-2 |
| Footnote | 13/18 | 400 | 0 | text-2 or text-3 |
| Caption | 12/16 | 500 | 0.2px | text-3 (minimum size) |

`font-variant-numeric: tabular-nums` only on numbers in columns and row values.

## Space, size, shape

- **Spacing:** 4px base; use only 4, 8, 12, 16, 20, 24, 32.
- **Sizes:** side margin 16px (24px at 900px and above); rows at least 44px tall; segmented control 32px tall.
- **Radii:** sections, tiles and cells 10px; chips 8px; sheet top corners 14px; segmented control and buttons full (999px).
- **Elevation:** none on cells. The sheet only gets `0 -8px 32px rgba(0,0,0,.35)` and a backdrop of rgba(8,11,20,.6).
- **Header material:** `background: rgba(20,26,46,.72); backdrop-filter: blur(20px) saturate(180%)`, sticky, with a hairline that shows only after scroll. Under `prefers-reduced-transparency: reduce` it becomes solid `--navy`.

## Motion tokens

| Token | Value | Use |
|---|---|---|
| `--press` | transform scale(.97), 100ms ease-out on `:active` and pointer-down | buttons, rows, segments |
| `--spring` | 300ms, `linear(0, 0.2459, 0.5865, 0.8227, 0.9384, 0.9813, 0.9952, 1)` (critically damped, response 0.3s) | segment thumb, sheet in and out |
| `--fade` | 150ms ease | reduced-motion replacement for every movement |

The sheet enters from the bottom (translateY 100% to 0) and leaves the same way. The thumb slides between segments. Nothing animates on load.

## Components

- **Header:** large title "Pulse" (mint). The status sentence (footnote, text-2) sits below it; the pink "Refresh" pill (32px tall, navy label) sits to the right. A failed source shows an outline alert icon and a plain sentence.
- **Segmented control:** All, Insurance, Loans, AI Agency. The track is `--navy-3`, the thumb `--mint` and the selected label `--on-mint`.
- **Hero cell:** label "Outstanding income" (footnote, text-3).
  - The value is a mint hero figure, or "Not recorded yet" in the empty state.
  - The sub-line (subhead) reads "S$X submitted, S$Y won and unpaid" and "S$Z in pipeline", with coverage "Income filled on N of M open cases".
- **Tiles:** three in a row, each a label (caption) over a value (tile value): pending cases, leads to contact, and to review. Case size appears inside a business tab only.
- **Grouped list:** a section label (footnote, text-3, 32px above, 8px below), then a cell with rows separated by inset hairlines (16px left inset).
  - Each row: a leading icon slot (optional), a title (body), a detail (footnote, text-2) and a trailing value (tabular, text).
  - A chevron marks rows that open a sheet.
- **Needs you:** the same grouped list, with an outline alert icon per row, ink text and a count. One 6px pink dot sits beside the section label when the list is not empty.
- **Lead row:** business name with its active total; an 8px segmented bar (2px gaps, 4px radius, mint ramp plus dead grey); then a counts sentence (footnote) and a quiet line (caption) for to review, dormant and stale.
- **Sheet:** a native `<dialog>` with 14px top radius on `--navy-2`. It has a grab bar (36x5, `--navy-3`), a title (headline), key and value rows, and a primary pink "Open in ClickUp" or "Open in Airtable" button.
- **Footer:** footnote text-3 paragraphs covering how the numbers work, sources, things held apart (GI) and unknowns.

## Copy rules

- Sentence case, plain words, no exclamation marks.
- Use commas and full stops; never the U+2014 dash, never middle-dot runs.
- Unknown is said as unknown, never shown as zero. "Not recorded yet" beats "S$0".
- Money is S$ with thousands separators and no decimals. Counts are whole numbers.

## Accessibility

- **Contrast:** the table above was computed with WCAG 2 and holds for every pair.
- **Focus:** keyboard focus rings are visible (`--focus`).
- **Semantics:** the segmented control is a `role="tablist"` with arrow-key support; the sheet traps focus through `<dialog>` and restores it on close.
- **Touch:** targets are at least 44px.
- **Preferences:** the page respects `prefers-reduced-motion` and `prefers-reduced-transparency`.
- **Data:** every bar has an accessible name with its counts, and a `<noscript>` summary carries the key numbers.
