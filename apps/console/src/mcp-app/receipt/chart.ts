// Chart geometry in a fixed 640 x 300 box, shared by the SVG figure and the PNG
// export. Times are epoch milliseconds (UTC); values are in the series unit.

import { formatCount, formatShortDate } from "./format";

export const CHART_WIDTH = 640;
export const CHART_HEIGHT = 300;
const PLOT = { left: 64, top: 14, right: 628, bottom: 262 };
const HALF_TICK = 6;
const DAY_MS = 86_400_000;

export type Point = { t: number; v: number };
export type BandPoint = { t: number; lower: number; upper: number };
export type Coords = [number, number];

export type ChartInput = {
  // Gaps (null) break a band or line where a period has no value.
  actual?: Point[];
  band?: (BandPoint | null)[];
  median?: (Point | null)[];
  baseline?: (Point | null)[];
  // Periods drawn hollow, such as points that had started before issue.
  flagged?: Point[];
  cutoff?: number | null;
  // Time labels for the x axis; evenly spaced when omitted.
  ticks?: number[];
  // Both arrays must be sorted by time.
};

export type ChartGeometry = {
  width: number;
  height: number;
  plot: { left: number; top: number; right: number; bottom: number };
  bands: Coords[][];
  medians: Coords[][];
  baselines: Coords[][];
  actual: Coords[];
  flagged: Coords[];
  cutoffX: number | null;
  xTicks: { x: number; label: string; anchor: "start" | "middle" | "end" }[];
  yTicks: { y: number; label: string }[];
};

function runs<T>(items: (T | null)[]): T[][] {
  const result: T[][] = [];
  let current: T[] = [];
  for (const item of items) {
    if (item === null) {
      if (current.length) result.push(current);
      current = [];
    } else current.push(item);
  }
  if (current.length) result.push(current);
  return result;
}

// Two identical samples still need a visible stroke or band.
function polyline(run: Coords[]): Coords[] {
  return run.length === 1 ? [[run[0][0] - HALF_TICK, run[0][1]], [run[0][0] + HALF_TICK, run[0][1]]] : run;
}

export function buildChart(input: ChartInput): ChartGeometry | null {
  const times: number[] = [];
  const values: number[] = [];
  const collect = (point: Point) => {
    times.push(point.t);
    values.push(point.v);
  };
  input.actual?.forEach(collect);
  input.flagged?.forEach(collect);
  input.median?.forEach(item => item && collect(item));
  input.baseline?.forEach(item => item && collect(item));
  input.band?.forEach(item => {
    if (item) {
      times.push(item.t);
      values.push(item.lower, item.upper);
    }
  });
  if (input.cutoff != null) times.push(input.cutoff);
  if (times.length === 0) return null;

  let tMin = Math.min(...times);
  let tMax = Math.max(...times);
  if (tMin === tMax) {
    tMin -= DAY_MS / 2;
    tMax += DAY_MS / 2;
  }
  let vMin = Math.min(...values);
  let vMax = Math.max(...values);
  if (vMin === vMax) {
    vMin -= 1;
    vMax += 1;
  }
  const pad = (vMax - vMin) * 0.08;
  vMin = vMin >= 0 ? Math.max(0, vMin - pad) : vMin - pad;
  vMax += pad;

  const x = (t: number) => round(PLOT.left + ((t - tMin) / (tMax - tMin)) * (PLOT.right - PLOT.left));
  const y = (v: number) => round(PLOT.bottom - ((v - vMin) / (vMax - vMin)) * (PLOT.bottom - PLOT.top));
  const toCoords = (points: Point[]): Coords[] => points.map(point => [x(point.t), y(point.v)]);

  const bands = runs(input.band ?? []).map(run => {
    if (run.length === 1) {
      const cx = x(run[0].t);
      return [[cx - HALF_TICK, y(run[0].upper)], [cx + HALF_TICK, y(run[0].upper)], [cx + HALF_TICK, y(run[0].lower)], [cx - HALF_TICK, y(run[0].lower)]] as Coords[];
    }
    const upper = run.map(item => [x(item.t), y(item.upper)] as Coords);
    const lower = run.map(item => [x(item.t), y(item.lower)] as Coords).reverse();
    return [...upper, ...lower];
  });

  const tickTimes = input.ticks?.length ? input.ticks.slice(0, 8) : [0, 1, 2, 3].map(i => tMin + ((tMax - tMin) * i) / 3);
  const xTicks = tickTimes.map((t, index) => ({
    x: x(t),
    label: formatShortDate(t),
    anchor: index === 0 ? ("start" as const) : index === tickTimes.length - 1 ? ("end" as const) : ("middle" as const),
  }));
  const yTicks = [0, 1, 2, 3, 4].map(i => {
    const v = vMin + ((vMax - vMin) * i) / 4;
    return { y: y(v), label: formatCount(v) };
  });

  return {
    width: CHART_WIDTH,
    height: CHART_HEIGHT,
    plot: PLOT,
    bands,
    medians: runs(input.median ?? []).map(run => polyline(toCoords(run))),
    baselines: runs(input.baseline ?? []).map(run => polyline(toCoords(run))),
    actual: toCoords(input.actual ?? []),
    flagged: toCoords(input.flagged ?? []),
    cutoffX: input.cutoff != null ? x(input.cutoff) : null,
    xTicks,
    yTicks,
  };
}

function round(value: number): number {
  return Math.round(value * 100) / 100;
}
