// Check the built site with the console's installed Playwright:
//   node site/scripts/check.mjs apps/console/node_modules/playwright/index.mjs <screenshot-dir> [axe.min.js]
import assert from 'node:assert/strict';
import { mkdir } from 'node:fs/promises';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [playwrightPath, output, axePath] = process.argv.slice(2);
const { chromium } = await import(pathToFileURL(resolve(playwrightPath)));
const base = process.env.SITE_URL ?? 'http://127.0.0.1:4176/';
const expected = { Retail: '0.57', Energy: '0.77', Macro: '0.81', 'Web traffic': '0.74' };
const browser = await chromium.launch();

try {
  await mkdir(output, { recursive: true });
  for (const [width, height] of [[1440, 900], [1024, 768], [768, 1024], [390, 844], [320, 700]]) {
    const page = await browser.newPage({ viewport: { width, height }, reducedMotion: 'reduce' });
    const errors = [];
    page.on('pageerror', error => errors.push(error.message));
    assert.equal((await page.goto(base)).status(), 200);
    await page.evaluate(() => document.fonts.ready);
    assert.equal((await page.locator('h1').innerText()).replace(/\s+/g, ' ').toLowerCase(), 'see what comes next. check it later.');
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), width, `no horizontal scroll at ${width}`);
    assert.equal(await page.locator('#plate .future').count(), 96);
    assert.equal(await page.locator('#plate .history').count(), 1);
    assert.equal(await page.locator('#plate .median').count(), 1);
    assert.equal(await page.locator('#vite-plate .future').count(), 8);
    assert.equal(await page.locator('#vite-plate .band').count(), 1);
    for (const [name, value] of Object.entries(expected)) {
      const row = page.locator('tbody tr', { has: page.locator('th', { hasText: name }) });
      assert.equal(await row.locator('td').first().locator('data').innerText(), value, name);
    }
    if (width === 1440) {
      const box = await page.locator('.hero .button').boundingBox();
      assert.ok(box.y + box.height <= height, 'primary action in the first viewport');
    }
    if (width === 390 || width === 1440) {
      await page.screenshot({ path: resolve(output, `first-${width}.png`) });
      await page.screenshot({ path: resolve(output, `full-${width}.png`), fullPage: true });
      if (axePath) {
        await page.addScriptTag({ path: axePath });
        const violations = await page.evaluate(async () => (await window.axe.run()).violations);
        assert.deepEqual(violations.map(({ id, nodes }) => ({ id, nodes: nodes.map(n => n.target) })), []);
      }
    }
    assert.deepEqual(errors, []);
    await page.close();
    console.log(`OK ${width}×${height}`);
  }

  // The cutoff control redraws the plate from the keyboard.
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
  await page.goto(base);
  const range = page.locator('#plate .cut-control input');
  assert.equal(await range.count(), 1);
  const before = await page.locator('#plate .history').getAttribute('d');
  await range.focus();
  await page.keyboard.press('ArrowLeft');
  await page.keyboard.press('ArrowLeft');
  assert.notEqual(await page.locator('#plate .history').getAttribute('d'), before);
  // The real plate's cutoff redraws the forecast and the in-band count.
  const vite = page.locator('#vite-plate .cut-control input');
  // The latest published cutoff comes after the npm outage days, so their bridge is drawn.
  assert.ok(await page.locator('#vite-plate .gap').getAttribute('d'));
  const median = await page.locator('#vite-plate .median').getAttribute('d');
  await vite.focus();
  await page.keyboard.press('ArrowLeft');
  assert.notEqual(await page.locator('#vite-plate .median').getAttribute('d'), median);
  // Stepping back crosses the npm outage days without sticking: every step is a new published cutoff.
  const dates = [];
  for (let i = 0; i < 12; i++) {
    await page.keyboard.press('ArrowLeft');
    dates.push(await page.locator('#vite-plate .readout .cut-date').textContent());
  }
  assert.equal(new Set(dates).size, dates.length);
  assert.match(await page.locator('#vite-plate .tally').textContent(), /^\d+ of \d+ later days inside the band$/);
  assert.equal(await page.locator('.copy').first().isVisible(), true);
  for (const href of ['LICENSE.txt', 'font-license.txt', 'favicon.svg', 'apple-touch-icon.png']) {
    assert.equal((await page.request.get(new URL(href, base).href)).status(), 200, href);
  }
  await page.close();

  // Without JavaScript the page is complete: plate, table and commands render.
  const context = await browser.newContext({ javaScriptEnabled: false });
  const plain = await context.newPage();
  await plain.goto(base);
  assert.equal(await plain.locator('#plate .future').count(), 96);
  assert.equal(await plain.locator('tbody tr').count(), 4);
  assert.equal(await plain.locator('#vite-plate .future').count(), 8);
  for (const control of await plain.locator('.cut-control').all()) assert.equal(await control.getAttribute('hidden'), '');
  await context.close();
  console.log('OK interaction and no-JavaScript checks');
} finally {
  await browser.close();
}
