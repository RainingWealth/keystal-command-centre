import React, {useMemo} from 'react';
import {useCurrentFrame} from 'remotion';
import {ACCENT, C, FONT_TEXT, prog, W} from '../styles/theme';
import {timeline, TimelineWord} from '../data/timeline';

type CapWord = TimelineWord & {accent: string};
type Page = {words: CapWord[]; start: number; end: number};

/** Pages are cut once, in scripts/build_timeline.py, so the burned-in captions and the .srt always match. */
const WORDS: CapWord[] = timeline.scenes.flatMap((s) => s.words.map((w) => ({...w, accent: ACCENT[s.accent]})));
const PAGES: Page[] = timeline.captionPages.map((p) => ({words: WORDS.slice(p.from, p.to), start: p.start, end: p.end}));

export const Captions: React.FC = () => {
  const frame = useCurrentFrame();
  const page = useMemo(() => PAGES.find((p) => frame >= p.start && frame < p.end), [frame]);
  if (!page) return null;

  const appear = prog(frame, page.start, 5);
  const disappear = 1 - prog(frame, page.end - 4, 4);
  const opacity = Math.min(appear, disappear);
  let active = -1;
  page.words.forEach((w, i) => {
    if (frame >= w.startFrame) active = i;
  });

  return (
    <>
      <div
        style={{
          position: 'absolute',
          left: 0,
          top: 1240,
          width: W,
          height: 300,
          background: 'linear-gradient(180deg, rgba(7,18,38,0) 0%, rgba(7,18,38,0.62) 45%, rgba(7,18,38,0) 100%)',
          opacity,
        }}
      />
      <div
        style={{
          position: 'absolute',
          left: (W - 860) / 2,
          width: 860,
          top: 1300,
          height: 170,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          textAlign: 'center',
          opacity,
          transform: `translateY(${(1 - appear) * 18}px)`,
          fontFamily: FONT_TEXT,
          fontWeight: 700,
          fontSize: 58,
          lineHeight: 1.3,
          letterSpacing: '-0.01em',
        }}
      >
        <div>
          {page.words.map((w, i) => {
            const isActive = i === active;
            const spoken = i <= active;
            const emph = w.emphasis;
            const bg = isActive ? (emph ? w.accent : C.cobalt) : 'transparent';
            const color = isActive ? (emph ? C.deep : C.off) : spoken ? (emph ? w.accent : C.off) : 'rgba(244,241,234,0.5)';
            return (
              <span
                key={w.i}
                style={{
                  display: 'inline-block',
                  padding: '0 9px',
                  margin: '2px 0',
                  borderRadius: 14,
                  background: bg,
                  color,
                  textShadow: isActive && emph ? 'none' : '0 2px 14px rgba(7,18,38,0.85)',
                  transform: isActive ? `scale(${1 + 0.05 * prog(frame, w.startFrame, 4)})` : 'scale(1)',
                }}
              >
                {w.text}
              </span>
            );
          })}
        </div>
      </div>
    </>
  );
};
