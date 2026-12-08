// Writes site/public/og-image.png (1200x630) from the built site: the wordmark, the
// headline and the engraved plate, in their final state. Run it against a preview
// of the current build, then rebuild so the PNG reaches site/dist:
//   npm --prefix site run build
//   npm --prefix site run preview -- --host 127.0.0.1 --port 4176
//   node site/scripts/og-image.mjs apps/console/node_modules/playwright/index.mjs
import { dirname, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const here = dirname(fileURLToPath(import.meta.url));
const [playwrightPath, baseArg] = process.argv.slice(2);
if (!playwrightPath) throw new Error('Usage: node site/scripts/og-image.mjs <playwright index.mjs> [base URL]');
const base = baseArg ?? process.env.SITE_URL ?? 'http://127.0.0.1:4176/';
const output = resolve(here, '../public/og-image.png');
const { chromium } = await import(pathToFileURL(resolve(playwrightPath)));
const browser = await chromium.launch();

try {
  const page = await browser.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1, reducedMotion: 'reduce' });
  await page.goto(base, { waitUntil: 'load' });
  await page.evaluate(() => document.fonts.ready);
  // Only the card's own elements stay: the wordmark, the headline and the plate.
  // The drag hint is interface text, and the coordinates crowd the masthead rule.
  await page.addStyleTag({
    content: '.skip, .masthead nav, .hero-lede, .actions, .plate figcaption, .plate .cut-control, .plate .ruler-label, .plate .coords { visibility: hidden !important; }',
  });
  await page.screenshot({ path: output, clip: { x: 0, y: 0, width: 1200, height: 630 } });
  console.log(`wrote ${output}`);
} finally {
  await browser.close();
}
