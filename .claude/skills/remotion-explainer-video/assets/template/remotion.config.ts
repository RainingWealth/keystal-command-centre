import {Config} from '@remotion/cli/config';
import {browserExecutable} from './scripts/browser.mjs';

if (browserExecutable) Config.setBrowserExecutable(browserExecutable);
Config.setVideoImageFormat('jpeg');
Config.setJpegQuality(95);
Config.setOverwriteOutput(true);
