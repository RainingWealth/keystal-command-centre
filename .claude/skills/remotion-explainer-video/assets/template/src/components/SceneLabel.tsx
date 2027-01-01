import React from 'react';
import {useCurrentFrame} from 'remotion';
import {useScene} from '../hooks/useCue';
import {timeline} from '../data/timeline';
import {C, CONTENT_W, EASE_OUT, FONT_TEXT, prog, SAFE, ZONE} from '../styles/theme';

/** Editorial index line: "02 — THE PROBLEM" + hairline that draws in. Label comes from narration.json; the number is the scene order. */
export const SceneLabel: React.FC<{color: string}> = ({color}) => {
  const scene = useScene();
  const num = (n: number) => String(n).padStart(2, '0');
  const index = timeline.scenes.findIndex((s) => s.id === scene.id) + 1;
  const frame = useCurrentFrame();
  const p = prog(frame, 2, 14);
  const line = prog(frame, 4, 24, EASE_OUT);
  return (
    <>
      <div
        style={{
          position: 'absolute',
          left: SAFE.left,
          top: ZONE.label,
          width: CONTENT_W,
          display: 'flex',
          alignItems: 'center',
          gap: 16,
          opacity: p,
          transform: `translateX(${(1 - p) * -24}px)`,
          fontFamily: FONT_TEXT,
          fontWeight: 600,
          fontSize: 27,
          letterSpacing: '0.14em',
          color: C.off,
        }}
      >
        <span style={{width: 14, height: 14, background: color, display: 'inline-block'}} />
        <span>
          {num(index)} — {scene.label}
        </span>
        <span style={{marginLeft: 'auto', color: C.slate}}>
          {num(index)}/{num(timeline.scenes.length)}
        </span>
      </div>
      <div
        style={{
          position: 'absolute',
          left: SAFE.left,
          top: ZONE.label + 44,
          height: 2,
          width: CONTENT_W * line,
          background: 'rgba(244,241,234,0.22)',
        }}
      />
    </>
  );
};
