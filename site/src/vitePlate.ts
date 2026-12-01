// The real plate: daily npm downloads of vite and, for every cutoff, the
// quantiles Timestral 28M forecast from the days published by then. The data
// comes from scripts/build_site_plate.py; nothing here is simulated. Timestral
// returns marginal quantiles, so the fan is a band and quantile lines, never
// sampled paths.
import RAW from './plate-data.json';

// npm reported 0 downloads for every package on days its counter was down;
// the build script stores those days as null. They are gaps, not outcomes.
const DATA = RAW as Omit<typeof RAW, 'values'> & { values: Array<number | null> };
const known = DATA.values.filter((v): v is number => v !== null);

export const VITE = {
  width: 1280,
  height: 560,
  left: 96,
  step: 9,
  top: 30,
  bottom: 490,
  horizon: DATA.horizon,
  minCut: DATA.cuts[0].cut,
  maxCut: DATA.cuts[DATA.cuts.length - 1].cut,
  days: DATA.values.length,
  label: DATA.label,
  delayDays: DATA.availability_delay_days,
} as const;

// The scale follows the observed downloads, rounded to 10M (values are stored in
// thousands). A forecast quantile beyond it is clipped at the plot's edge.
const GRID_STEP = 10000;
const low = Math.floor((Math.min(...known) * 0.9) / GRID_STEP) * GRID_STEP;
const high = Math.ceil((Math.max(...known) * 1.1) / GRID_STEP) * GRID_STEP;

export const vx = (i: number) => VITE.left + i * VITE.step;
export const vy = (thousands: number) => VITE.bottom - ((thousands - low) / (high - low)) * (VITE.bottom - VITE.top);

const path = (points: Array<[number, number]>) =>
  points.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join('');

// The observed line, plus dashed bridges over the days npm reported nothing.
// A bridge joins the published days on either side; it is not a value.
const observed = (from: number, to: number) => {
  let line = '';
  let gaps = '';
  let previous: [number, number] | null = null;
  let skipped = false;
  for (let i = from; i <= to; i++) {
    const v = DATA.values[i];
    if (v === null) {
      skipped = true;
      continue;
    }
    const point: [number, number] = [vx(i), vy(v)];
    const at = `${point[0].toFixed(1)},${point[1].toFixed(1)}`;
    if (previous && skipped) {
      gaps += `M${previous[0].toFixed(1)},${previous[1].toFixed(1)}L${at}`;
      line += `M${at}`;
    } else line += `${previous ? 'L' : 'M'}${at}`;
    previous = point;
    skipped = false;
  }
  return { line, gaps };
};

export function dayAt(index: number) {
  const day = new Date(`${DATA.first_day}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() + index);
  return day;
}

const iso = (index: number) => dayAt(index).toISOString().slice(0, 10);

// Gridlines every 10M downloads a day, labelled in millions.
export const GRID = Array.from({ length: (high - low) / GRID_STEP + 1 }, (_, i) => {
  const value = low + i * GRID_STEP;
  return { y: vy(value), label: `${value / 1000}M` };
});

// One tick at the first of each month.
export const MONTHS = Array.from({ length: VITE.days }, (_, i) => i)
  .filter(i => dayAt(i).getUTCDate() === 1)
  .map(i => ({ x: vx(i), label: dayAt(i).toLocaleString('en', { month: 'short', timeZone: 'UTC' }).toUpperCase() }));

export interface VitePlate {
  cut: number;
  cutX: number;
  cutY: number;
  cutDay: string;
  history: string;
  gaps: string;
  later: Array<[number, number]>;
  band: string;
  futures: string[];
  median: string;
  inside: number;
  scored: number;
}

// A cutoff stops only on days npm published, so the fan always opens from a value.
export const CUTS = DATA.cuts.filter(({ cut }) => DATA.values[cut] !== null).map(({ cut }) => cut);
export const CUT_COUNT = CUTS.length;

// The nearest published cutoff, preferring the earlier one on a tie.
const snap = (cut: number) =>
  CUTS.reduce((best, c) => (Math.abs(c - cut) < Math.abs(best - cut) ? c : best), CUTS[0]);

// The plate opens on the latest cutoff: a fixed rule, not the most flattering one.
export const DEFAULT_CUT = CUTS[CUTS.length - 1];

export function drawVite(cut: number = DEFAULT_CUT): VitePlate {
  const k = snap(Math.round(cut));
  const { quantiles } = DATA.cuts[k - VITE.minCut];
  const cutX = vx(k);
  const cutY = vy(DATA.values[k] as number);
  const { line: history, gaps } = observed(0, k);
  const later: Array<[number, number]> = [];
  for (let h = 1; h <= VITE.horizon && k + h < VITE.days; h++) {
    const v = DATA.values[k + h];
    if (v !== null) later.push([vx(k + h), vy(v)]);
  }
  const line = (values: number[]): Array<[number, number]> => [[cutX, cutY], ...values.map((v, h): [number, number] => [vx(k + h + 1), vy(v)])];
  const lines = quantiles.map(line);
  const middle = Math.floor(lines.length / 2);
  const band = `${path(lines[lines.length - 1])}${path([...lines[0]].reverse()).replace(/^M/, 'L')}Z`;
  // Later days that fell inside the 10–90% band: a measured count, not a claim.
  const lo = quantiles[0];
  const hi = quantiles[quantiles.length - 1];
  let inside = 0;
  let scored = 0;
  for (let h = 0; h < VITE.horizon; h++) {
    const actual = DATA.values[k + h + 1];
    if (actual === null) continue;
    scored++;
    if (actual >= lo[h] && actual <= hi[h]) inside++;
  }
  return {
    cut: k,
    cutX,
    cutY,
    cutDay: iso(k),
    history,
    gaps,
    later,
    band,
    futures: lines.filter((_, i) => i !== middle).map(path),
    median: path(lines[middle]),
    inside,
    scored,
  };
}

// Every cutoff together, so a lucky or unlucky cutoff is read against the whole.
export const TOTAL = CUTS.reduce(
  (sum, cut) => {
    const { inside, scored } = drawVite(cut);
    return { inside: sum.inside + inside, scored: sum.scored + scored };
  },
  { inside: 0, scored: 0 },
);
