// The engraved plate: daily npm downloads of vite, a cutoff, and the forecast
// Timestral 28M issued from what was published by that cutoff. The data comes
// from scripts/build_site_plate.py; nothing here is simulated, so the static
// render and the browser draw the same plate.
import DATA from './plate-data.json';

export const PLATE = {
  width: 1000,
  height: 1000,
  left: 40,
  step: 10,
  horizon: DATA.horizon,
  historyWindow: 22,
  defaultCut: 46,
  minCut: DATA.cuts[0].cut,
  maxCut: DATA.cuts[DATA.cuts.length - 1].cut,
} as const;

export const PLATE_DATA = {
  label: DATA.label,
  firstDay: DATA.first_day,
  delayDays: DATA.availability_delay_days,
  model: DATA.model,
  levels: DATA.levels,
};

// Higher values sit higher on the plate, inside the band the rings frame.
const TOP = 380;
const BOTTOM = 680;
const all = [...DATA.values, ...DATA.cuts.flatMap(c => [...c.quantiles[0], ...c.quantiles[c.quantiles.length - 1]])];
const low = Math.min(...all);
const high = Math.max(...all);
const yOf = (value: number) => BOTTOM - ((value - low) / (high - low)) * (BOTTOM - TOP);

export const SERIES: number[] = DATA.values.map(yOf);

export const xAt = (i: number) => PLATE.left + i * PLATE.step;

const path = (points: Array<[number, number]>) =>
  points.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join('');

export interface Plate {
  cut: number;
  cutX: number;
  cutY: number;
  cutDay: string;
  history: string;
  later: Array<[number, number]>;
  band: string;
  futures: string[];
  median: string;
}

export function dayAt(index: number) {
  const day = new Date(`${DATA.first_day}T00:00:00Z`);
  day.setUTCDate(day.getUTCDate() + index);
  return day.toISOString().slice(0, 10);
}

export function drawPlate(cut: number = PLATE.defaultCut): Plate {
  const k = Math.max(PLATE.minCut, Math.min(PLATE.maxCut, Math.round(cut)));
  const forecast = DATA.cuts[k - PLATE.minCut];
  const cutX = xAt(k);
  const cutY = SERIES[k];
  // The last stretch of history before the cutoff, so the line starts right of
  // the headline while the rings run beneath it.
  const from = Math.max(0, k - PLATE.historyWindow);
  const history = path(SERIES.slice(from, k + 1).map((y, i) => [xAt(from + i), y]));
  const later: Array<[number, number]> = [];
  for (let h = 1; h <= PLATE.horizon && k + h < SERIES.length; h++) later.push([xAt(k + h), SERIES[k + h]]);
  // Each quantile starts at the last published value, so the fan opens from the cutoff.
  const line = (values: number[]): Array<[number, number]> => [[cutX, cutY], ...values.map((v, h): [number, number] => [xAt(k + h + 1), yOf(v)])];
  const lines = forecast.quantiles.map(line);
  const middle = Math.floor(lines.length / 2);
  const outer = lines[lines.length - 1];
  const inner = lines[0];
  const band = `${path(outer)}${path([...inner].reverse()).replace(/^M/, 'L')}Z`;
  const futures = lines.filter((_, i) => i !== middle).map(path);
  return { cut: k, cutX, cutY, cutDay: dayAt(k), history, later, band, futures, median: path(lines[middle]) };
}
