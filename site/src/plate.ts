// The engraved plate: an illustrative daily series, the cutoff, and futures
// sampled from what was known at that cutoff. Deterministic, so the static
// render and the browser draw the same plate.

export const PLATE = {
  width: 1000,
  height: 1000,
  left: 40,
  step: 10,
  points: 93,
  horizon: 44,
  samples: 96,
  historyWindow: 22,
  defaultCut: 46,
  minCut: 18,
  maxCut: 78,
} as const;

function seeded(seed: number) {
  let state = seed;
  return () => {
    state = (state * 16807) % 2147483647;
    return state / 2147483647;
  };
}

function normal(random: () => number) {
  const u = random() || 1e-9;
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * random());
}

const level = (i: number) => 540 + 52 * Math.sin(i / 2.6) + 34 * Math.sin(i / 9);

// The series a user would have observed, including what arrived later.
export const SERIES: number[] = (() => {
  const random = seeded(20261129);
  return Array.from({ length: PLATE.points + PLATE.horizon }, (_, i) => level(i) + normal(random) * 11);
})();

export const xAt = (i: number) => PLATE.left + i * PLATE.step;

const path = (points: Array<[number, number]>) =>
  points.map(([x, y], i) => `${i ? 'L' : 'M'}${x.toFixed(1)},${y.toFixed(1)}`).join('');

export interface Plate {
  cut: number;
  cutX: number;
  cutY: number;
  history: string;
  later: Array<[number, number]>;
  futures: string[];
  median: string;
}

export function drawPlate(cut: number = PLATE.defaultCut): Plate {
  const k = Math.max(PLATE.minCut, Math.min(PLATE.maxCut, Math.round(cut)));
  const random = seeded(7919 + k);
  const cutX = xAt(k);
  const cutY = SERIES[k];
  // The last stretch of history before the cutoff, so the line starts right of
  // the headline while the rings run beneath it.
  const from = Math.max(0, k - PLATE.historyWindow);
  const history = path(SERIES.slice(from, k + 1).map((y, i) => [xAt(from + i), y]));
  const steps = Math.min(PLATE.horizon, PLATE.points - 1 - k + PLATE.horizon);
  const later: Array<[number, number]> = [];
  for (let h = 1; h <= steps && k + h < SERIES.length; h++) later.push([xAt(k + h), SERIES[k + h]]);
  // The model only knows the seasonal level and the last observed offset.
  const offset = cutY - level(k);
  const centre = (h: number) => level(k + h) + offset * Math.exp(-h / 6);
  const median = path(Array.from({ length: steps + 1 }, (_, h) => [xAt(k + h), h ? centre(h) : cutY]));
  const futures = Array.from({ length: PLATE.samples }, () => {
    let drift = 0;
    const points: Array<[number, number]> = [[cutX, cutY]];
    for (let h = 1; h <= steps; h++) {
      drift += normal(random) * 3.4;
      points.push([xAt(k + h), centre(h) + drift * Math.sqrt(h) * 0.9 + normal(random) * 4]);
    }
    return path(points);
  });
  return { cut: k, cutX, cutY, history, later, futures, median };
}
