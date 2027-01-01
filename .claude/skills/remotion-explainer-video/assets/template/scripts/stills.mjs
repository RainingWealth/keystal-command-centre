// Render stills from one bundle (a few seconds each):
//   node scripts/stills.mjs <outDir> <f1,f2,...> [scale] [--safe]   review frames; --safe draws the safe zones
//   node scripts/stills.mjs --cover                                 deliverables/cover.png, full size, no captions
import {bundle} from '@remotion/bundler';
import {renderStill, selectComposition} from '@remotion/renderer';
import path from 'node:path';
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {browserExecutable} from './browser.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const cover = process.argv.includes('--cover');
const [outDir, frames, scale = '0.5'] = process.argv.slice(2).filter((a) => !a.startsWith('--'));
if (!cover && !frames) throw new Error('usage: stills.mjs <outDir> <f1,f2,...> [scale] [--safe] | --cover');

const {coverFrame} = JSON.parse(fs.readFileSync(path.join(root, 'src/data/timeline.json'), 'utf8'));
const shots = cover
  ? [{frame: coverFrame, output: path.join(root, 'deliverables/cover.png')}]
  : frames.split(',').map((f) => ({frame: Number(f), output: path.join(outDir, `f${f.padStart(4, '0')}.png`)}));
const inputProps = {captions: !cover, debug: process.argv.includes('--safe')};

const serveUrl = await bundle({entryPoint: path.join(root, 'src/index.ts'), publicDir: path.join(root, 'public')});
const composition = await selectComposition({serveUrl, id: 'Explainer', inputProps, browserExecutable});
for (const s of shots) {
  fs.mkdirSync(path.dirname(s.output), {recursive: true});
  await renderStill({composition, serveUrl, inputProps, browserExecutable, ...s, imageFormat: 'png', scale: cover ? 1 : Number(scale)});
  console.log('wrote', s.output);
}
