// Draws site/public/play-og.png, the share image of the game page, from the
// first round's published days. It never shows what happened next.
//   node site/scripts/play-og.mjs apps/console/node_modules/playwright/index.mjs
import { readFile } from 'node:fs/promises';
import { resolve } from 'node:path';

const { chromium } = await import(resolve(process.argv[2]));
const data = JSON.parse(await readFile(new URL('../src/play-data.json', import.meta.url)));
const font = async name => (await readFile(new URL(`../src/fonts/${name}.woff2`, import.meta.url))).toString('base64');
const round = data.rounds[0];
const top = Math.max(...round.shown) * 2.2;
const points = round.shown.map((v, i) => [48 + (i / (round.shown.length - 1)) * 600, 590 - (v / top) * 200]);
const line = points.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join('');
const [cx, cy] = points.at(-1);
const html = `<style>
@font-face{font-family:Anton;src:url(data:font/woff2;base64,${await font('anton-400-latin')})}
@font-face{font-family:Mono;src:url(data:font/woff2;base64,${await font('jetbrains-mono-latin')})}
body{margin:0}text{font-family:Anton;fill:#151310}.m{font-family:Mono;fill:#2140a8;font-size:18px;letter-spacing:2px}
</style><svg width="1200" height="630"><rect width="1200" height="630" fill="#efe7d6"/>
<text x="48" y="62" font-size="34">FORECAST ANYTHING</text><rect x="48" y="84" width="1104" height="1.5" fill="#151310"/>
<text x="48" y="232" font-size="112">CAN YOU BEAT</text><text x="48" y="352" font-size="112">THE MODEL?</text>
<path d="${line}" fill="none" stroke="#151310" stroke-width="3"/>
<line x1="${cx}" x2="${cx}" y1="330" y2="600" stroke="#b8301c" stroke-width="2"/><circle cx="${cx}" cy="${cy}" r="9" fill="#b8301c"/>
<path d="M${cx},${cy} C ${cx + 150},${cy - 20} ${cx + 230},${cy - 200} ${cx + 330},${cy - 150} S ${cx + 440},${cy - 20} 1140,${cy - 30}" fill="none" stroke="#151310" stroke-width="6" stroke-dasharray="16 14" stroke-linecap="round"/>
<text x="900" y="570" font-size="44">DRAW IT</text><text class="m" x="${cx + 16}" y="598">KNOWN UNTIL HERE</text></svg>`;
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1200, height: 630 } });
await page.setContent(html);
await page.evaluate(() => document.fonts.ready);
await page.screenshot({ path: new URL('../public/play-og.png', import.meta.url).pathname });
await browser.close();
