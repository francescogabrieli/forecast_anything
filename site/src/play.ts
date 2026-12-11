// "Beat the model": the player draws the days after a cutoff, then sees what
// happened and what Timestral forecast. Rounds come from
// scripts/build_play_data.py; nothing is simulated and nothing leaves the page.
import DATA from './play-data.json';
import { shareText, scoreImage, type Result } from './playShare';

type Round = (typeof DATA.rounds)[number];

const el = <T extends Element = HTMLElement>(id: string) => document.getElementById(id) as unknown as T;
const chart = el<SVGSVGElement>('chart');
const game = el('game');
const end = el('end');
const status = el('status');
const reveal = el<HTMLButtonElement>('reveal');
const next = el<HTMLButtonElement>('next');
const clear = el<HTMLButtonElement>('clear');
const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

let index = 0;
let results: Result[] = [];
let guess: Array<number | null> = [];
let revealed = false;
let cursor = -1;
let last: [number, number] | null = null;

const round = (): Round => DATA.rounds[index];
const days = () => round().actual.length;

export const short = (v: number) =>
  v >= 1e6 ? `${+(v / 1e6).toFixed(1)}M` : v >= 1e4 ? `${Math.round(v / 1e3)}k` : v >= 1e3 ? `${+(v / 1e3).toFixed(1)}k` : String(Math.round(v));

const date = (offset: number) => {
  const d = new Date(`${round().cutoff}T00:00:00Z`);
  d.setUTCDate(d.getUTCDate() + offset);
  return d.toLocaleDateString('en-GB', { day: 'numeric', month: 'short', timeZone: 'UTC' });
};

// Geometry follows the element's real size, so strokes and labels stay legible
// on a phone.
function box() {
  const { width, height } = chart.getBoundingClientRect();
  const left = 46;
  const right = 10;
  const top = 14;
  const bottom = 28;
  const total = round().shown.length + days() - 1;
  // The days to guess get at least half of the width.
  const cutX = left + (width - left - right) * (width < 560 ? 0.34 : 0.5);
  const known = (i: number) => left + (i / (round().shown.length - 1)) * (cutX - left);
  const ahead = (h: number) => cutX + ((h + 1) / days()) * (width - right - cutX);
  const y = (v: number) => height - bottom - (Math.min(v, round().ceiling) / round().ceiling) * (height - top - bottom);
  return { width, height, left, right, top, bottom, total, cutX, known, ahead, y };
}

const path = (points: Array<[number, number]>) =>
  points.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join('');

function draw(animate = false) {
  const b = box();
  const r = round();
  const base = b.height - b.bottom;
  chart.setAttribute('viewBox', `0 0 ${b.width} ${b.height}`);
  const start: [number, number] = [b.cutX, b.y(r.shown[r.shown.length - 1])];
  const line = (values: number[]) => path([start, ...values.map((v, h): [number, number] => [b.ahead(h), b.y(v)])]);
  let s = `<defs><pattern id="hatch" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><line x1="0" y1="0" x2="0" y2="5" stroke="#151310" opacity="0.4"/></pattern></defs>`;
  if (!revealed) s += `<rect class="zone" x="${b.cutX}" y="${b.top}" width="${b.width - b.right - b.cutX}" height="${base - b.top}"/>`;
  for (let i = 0; i <= 4; i++) {
    const v = (r.ceiling * i) / 4;
    s += `<line class="grid" x1="${b.left}" x2="${b.width - b.right}" y1="${b.y(v)}" y2="${b.y(v)}"/><text x="${b.left - 7}" y="${b.y(v) + 4}" text-anchor="end">${short(v)}</text>`;
  }
  s += `<line class="axis" x1="${b.left}" x2="${b.width - b.right}" y1="${base}" y2="${base}"/>`;
  s += `<text x="${b.left}" y="${b.height - 8}">${date(1 - r.shown.length)}</text><text x="${b.cutX}" y="${b.height - 8}" text-anchor="middle">${date(0)}</text><text x="${b.width - b.right}" y="${b.height - 8}" text-anchor="end">${date(days())}</text>`;
  s += `<path class="known" d="${path(r.shown.map((v, i): [number, number] => [b.known(i), b.y(v)]))}"/>`;
  if (revealed) {
    const low = path([start, ...r.low.map((v, h): [number, number] => [b.ahead(h), b.y(v)])]);
    const high = path([start, ...r.high.map((v, h): [number, number] => [b.ahead(h), b.y(v)])].reverse()).replace(/^M/, 'L');
    s += `<path class="band" style="fill:url(#hatch)" d="${low}${high}Z"/><path class="model" d="${line(r.median)}"/>`;
  }
  const drawn = guess.findIndex(v => v === null);
  const mine = (drawn === -1 ? guess : guess.slice(0, drawn)) as number[];
  if (mine.length) s += `<path class="you" d="${line(mine)}"/>`;
  else if (!revealed) s += `<text class="prompt" x="${(b.cutX + b.width - b.right) / 2}" y="${b.top + (base - b.top) * 0.3}" text-anchor="middle">DRAW HERE</text>`;
  if (revealed) {
    s += `<path class="truth" id="truth" pathLength="1" d="${line(r.actual)}"/>`;
    s += r.actual.map((v, h) => `<circle class="dot" cx="${b.ahead(h)}" cy="${b.y(v)}" r="2.8"/>`).join('');
  }
  s += `<line class="cut" x1="${b.cutX}" x2="${b.cutX}" y1="${b.top}" y2="${base}"/><circle class="cut-dot" cx="${start[0]}" cy="${start[1]}" r="5"/>`;
  if (!revealed && cursor >= 0 && guess[cursor] !== null && document.activeElement === chart)
    s += `<circle class="cut-dot" cx="${b.ahead(cursor)}" cy="${b.y(guess[cursor]!)}" r="5"/>`;
  chart.innerHTML = s;
  if (animate && !reduced)
    el<SVGPathElement>('truth').animate(
      [{ strokeDasharray: '1', strokeDashoffset: '1' }, { strokeDasharray: '1', strokeDashoffset: '0' }],
      { duration: 1100, easing: 'cubic-bezier(0.16, 1, 0.3, 1)' },
    );
}

function update() {
  const done = guess.filter(v => v !== null).length;
  reveal.disabled = done < days();
  if (!revealed)
    status.textContent = done === 0
      ? `Drag from the red dot to the right edge: ${days()} days.`
      : done < days()
        ? `${done} of ${days()} days drawn. Keep going to the right edge.`
        : 'Done. Redraw any part, or reveal.';
  draw();
}

// Fill every day between two pointer positions, so a fast stroke leaves no hole.
function put(day: number, value: number) {
  const from = last ?? [-1, round().shown[round().shown.length - 1]];
  const filled = guess.findIndex(v => v === null);
  const origin: [number, number] = last ?? (filled !== -1 && day > filled
    ? [filled - 1, filled ? guess[filled - 1]! : from[1]]
    : [day, value]);
  const [a, va] = origin;
  const step = day >= a ? 1 : -1;
  for (let d = a; ; d += step) {
    if (d >= 0) guess[d] = d === day ? value : va + ((value - va) * (d - a)) / (day - a);
    if (d === day) break;
  }
  last = [day, value];
  cursor = day;
}

function point(event: PointerEvent) {
  const b = box();
  const r = chart.getBoundingClientRect();
  const x = event.clientX - r.left;
  const y = event.clientY - r.top;
  const step = (b.width - b.right - b.cutX) / days();
  const day = Math.max(0, Math.min(days() - 1, Math.round((x - b.cutX) / step) - 1));
  const share = (b.height - b.bottom - y) / (b.height - b.top - b.bottom);
  put(day, Math.max(0, Math.min(1, share)) * round().ceiling);
  update();
}

chart.addEventListener('pointerdown', event => {
  if (revealed) return;
  chart.setPointerCapture(event.pointerId);
  last = null;
  point(event);
});
chart.addEventListener('pointermove', event => {
  if (!revealed && chart.hasPointerCapture(event.pointerId)) point(event);
});

chart.addEventListener('keydown', event => {
  if (revealed || !event.key.startsWith('Arrow')) return;
  event.preventDefault();
  const previous = cursor >= 0 ? guess[cursor]! : round().shown[round().shown.length - 1];
  const nudge = round().ceiling / 50;
  if (event.key === 'ArrowRight' && cursor < days() - 1) {
    cursor += 1;
    guess[cursor] ??= previous;
  } else if (event.key === 'ArrowLeft' && cursor > 0) cursor -= 1;
  else if (cursor >= 0)
    guess[cursor] = Math.max(0, Math.min(round().ceiling, previous + (event.key === 'ArrowUp' ? nudge : -nudge)));
  last = null;
  update();
  if (cursor >= 0) status.textContent = `${date(cursor + 1)}: ${short(guess[cursor]!)} ${round().unit}.`;
});

const error = (values: number[]) =>
  values.reduce((sum, v, h) => sum + Math.abs(v - round().actual[h]), 0) / values.length;

function show() {
  const r = round();
  guess = Array<number | null>(r.actual.length).fill(null);
  revealed = false;
  cursor = -1;
  last = null;
  game.classList.remove('revealed');
  el('round-title').textContent = r.title;
  el('progress').textContent = `Round ${index + 1} of ${DATA.rounds.length}`;
  el('question').textContent = r.question;
  chart.setAttribute('aria-label', `${r.title}: draw the ${r.actual.length} days after ${date(0)}`);
  reveal.hidden = false;
  clear.hidden = false;
  next.hidden = true;
  update();
}

reveal.addEventListener('click', () => {
  const r = round();
  const you = error(guess as number[]);
  const model = error(r.median);
  const won = you < model;
  results[index] = { title: r.title, unit: r.unit, you, model, won };
  revealed = true;
  game.classList.add('revealed');
  reveal.hidden = true;
  clear.hidden = true;
  next.hidden = false;
  next.textContent = index === DATA.rounds.length - 1 ? 'See your score' : 'Next round';
  status.innerHTML = `<strong>${won ? 'You win.' : 'The model wins.'}</strong> Average miss per day: you <data>${short(you)}</data>, model <data>${short(model)}</data> ${r.unit}.`;
  draw(true);
  next.focus({ preventScroll: true });
});

clear.addEventListener('click', () => {
  guess.fill(null);
  cursor = -1;
  last = null;
  update();
});

const wins = () => results.filter(r => r.won).length;

next.addEventListener('click', () => {
  if (index < DATA.rounds.length - 1) {
    index += 1;
    show();
    el('round-title').scrollIntoView({ block: 'nearest' });
    return;
  }
  game.hidden = true;
  end.hidden = false;
  el('end-title').textContent = wins()
    ? `You beat the model in ${wins()} of ${results.length} rounds`
    : `The model won all ${results.length} rounds`;
  el('rounds-list').innerHTML = results
    .map(r => `<li><b>${r.title}</b><em>${r.won ? 'You' : 'Model'}</em><data>Average miss: you ${short(r.you)} · model ${short(r.model)} ${r.unit}</data></li>`)
    .join('');
  el('share-status').textContent = '';
  el('end-title').focus();
});

el('again').addEventListener('click', () => {
  index = 0;
  results = [];
  end.hidden = true;
  game.hidden = false;
  show();
});

el('share').addEventListener('click', async () => {
  const text = shareText(wins(), results.length);
  const url = `${location.origin}${location.pathname}`;
  const note = el('share-status');
  try {
    if (navigator.share) await navigator.share({ text, url });
    else {
      await navigator.clipboard.writeText(`${text} ${url}`);
      note.textContent = 'Copied. Paste it anywhere.';
    }
  } catch (reason) {
    if ((reason as Error).name !== 'AbortError') note.textContent = `Copy this: ${text} ${url}`;
  }
});

el('save').addEventListener('click', async () => {
  const link = document.createElement('a');
  link.href = await scoreImage(results, short);
  link.download = 'beat-the-model.png';
  link.click();
});

new ResizeObserver(() => !game.hidden && draw()).observe(chart);
chart.addEventListener('focus', () => draw());
chart.addEventListener('blur', () => draw());
game.hidden = false;
show();
