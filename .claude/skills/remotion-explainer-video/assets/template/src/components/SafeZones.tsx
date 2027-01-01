import React from 'react';
import {H, SAFE, W, ZONE} from '../styles/theme';

/** Review overlay: red = covered by the platform's own buttons and text, yellow = caption band. Never in the final render. */
export const SafeZones: React.FC = () => (
  <svg width={W} height={H} style={{position: 'absolute', inset: 0}}>
    <rect x={0} y={0} width={W} height={SAFE.top} fill="red" opacity={0.25} />
    <rect x={0} y={SAFE.bottom} width={W} height={H - SAFE.bottom} fill="red" opacity={0.25} />
    <rect x={SAFE.right} y={SAFE.top} width={W - SAFE.right} height={SAFE.bottom - SAFE.top} fill="red" opacity={0.25} />
    <rect x={SAFE.left} y={ZONE.captionTop} width={SAFE.right - SAFE.left} height={ZONE.captionBottom - ZONE.captionTop} fill="none" stroke="yellow" strokeWidth={4} />
  </svg>
);
