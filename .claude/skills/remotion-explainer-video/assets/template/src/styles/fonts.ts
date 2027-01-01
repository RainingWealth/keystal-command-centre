import {loadFont} from '@remotion/fonts';
import {staticFile} from 'remotion';

const defs: Array<[string, string, string]> = [
  ['Explainer Display', 'fonts/InterDisplay-Black.woff2', '900'],
  ['Explainer Display', 'fonts/InterDisplay-ExtraBold.woff2', '800'],
  ['Explainer Display', 'fonts/InterDisplay-Bold.woff2', '700'],
  ['Explainer Text', 'fonts/Inter-Regular.woff2', '400'],
  ['Explainer Text', 'fonts/Inter-Medium.woff2', '500'],
  ['Explainer Text', 'fonts/Inter-SemiBold.woff2', '600'],
  ['Explainer Text', 'fonts/Inter-Bold.woff2', '700'],
];

/** Resolves when every font file is loaded (offline, from public/fonts). */
export const fontsReady: Promise<unknown> = Promise.all(
  defs.map(([family, file, weight]) => loadFont({family, url: staticFile(file), weight})),
);
