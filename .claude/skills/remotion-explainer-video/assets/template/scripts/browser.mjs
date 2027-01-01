// Which Chromium Remotion should use: REMOTION_BROWSER, else a Playwright headless shell already on this machine
// (Claude cloud containers have one), else null and Remotion downloads its own.
import fs from 'node:fs';
import path from 'node:path';

const fromPlaywright = () => {
  const root = process.env.PLAYWRIGHT_BROWSERS_PATH || '/opt/pw-browsers';
  if (!fs.existsSync(root)) return null;
  for (const dir of fs.readdirSync(root).filter((d) => d.startsWith('chromium_headless_shell-')).sort().reverse()) {
    for (const sub of fs.readdirSync(path.join(root, dir))) {
      const exe = path.join(root, dir, sub, 'chrome-headless-shell');
      if (fs.existsSync(exe)) return exe;
    }
  }
  return null;
};

export const browserExecutable = process.env.REMOTION_BROWSER || fromPlaywright();
if (process.argv[2] === '--print') console.log(browserExecutable ?? '');
