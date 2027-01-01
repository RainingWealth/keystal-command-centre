import raw from './timeline.json';
import type {AccentName} from '../styles/theme';

export type TimelineWord = {i: number; text: string; spoken: string; startFrame: number; endFrame: number; emphasis: boolean};
export type TimelineScene = {
  id: string;
  name: string;
  label: string;
  accent: AccentName;
  start: number;
  duration: number;
  voStart: number;
  voFrames: number;
  voEnd: number;
  voFile: string;
  words: TimelineWord[];
  cues: Record<string, number>; // scene-relative frame where the cued word starts
};
export type Timeline = {
  fps: number;
  width: number;
  height: number;
  totalFrames: number;
  coverFrame: number;
  scenes: TimelineScene[];
  captionPages: {from: number; to: number; start: number; end: number}[]; // word range over all scenes, absolute frames
};

export const timeline = raw as unknown as Timeline;
