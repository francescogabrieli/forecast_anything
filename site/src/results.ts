// V1 holdout, evaluated once under benchmarks/v1-holdout-protocol.md.
// Source: benchmarks/v1-holdout-results.md (commit 98cab41). Do not edit by hand.

export interface Domain {
  name: string;
  data: string;
  horizon: string;
  /** Timestral 123M MASE divided by seasonal-naive MASE. */
  relativeMase: number;
  /** MASE of the automatic choice divided by the best single Timestral. */
  choiceRatio: number;
  /** Share of outcomes inside the 80% interval. */
  coverage80: number;
  windows: string;
}

export const DOMAINS: Domain[] = [
  { name: 'Retail', data: 'M5, 33 sales series', horizon: '28 days', relativeMase: 0.567, choiceRatio: 1.0, coverage80: 0.841, windows: '924 series-origins' },
  { name: 'Energy', data: 'Household reactive power', horizon: '24 hours', relativeMase: 0.7664, choiceRatio: 1.0, coverage80: 0.786, windows: '48 origins' },
  { name: 'Macro', data: 'M4 daily, 200 series', horizon: '14 days', relativeMase: 0.8111, choiceRatio: 1.001, coverage80: 0.833, windows: '400 series-origins' },
  { name: 'Web traffic', data: 'English Wikipedia', horizon: '7 days', relativeMase: 0.743, choiceRatio: 1.0, coverage80: 0.831, windows: '11 origins' },
];

export const REPO = 'https://github.com/francescogabrieli/forecast_anything';
export const RESULTS_URL = `${REPO}/blob/main/benchmarks/v1-holdout-results.md`;
export const PROTOCOL_URL = `${REPO}/blob/main/benchmarks/v1-holdout-protocol.md`;
