// The headline answer for a backtest report: which model error is lower, how
// the ratio and the interval coverage read. Pure functions over the stored
// summary; nothing here recomputes a score.

import type { BacktestPresentation } from "../../api/schema.generated";

export type Summary = BacktestPresentation["summary"];
export type Coverage = Summary["partition_interval_coverage"][number];

const HOURS: Record<string, number> = { min: 1 / 60, h: 1, d: 24, w: 168, mo: 720 };

// Names the seasonal-naive comparator from its period and the series cadence,
// for example period 7 on daily data is the weekly seasonal baseline.
export function baselineLabel(period: number, frequency: string): string {
  if (period === 1) return "previous-period baseline";
  const match = /^([1-9][0-9]*)(min|mo|[hdw])$/.exec(frequency);
  if (match) {
    const hours = HOURS[match[2]] * Number(match[1]) * period;
    if (Math.abs(hours - 168) < 1e-9) return "weekly seasonal baseline";
    if (Math.abs(hours - 24) < 1e-9) return "daily seasonal baseline";
  }
  return `seasonal baseline with period ${period}`;
}

function unavailableVerdict(reason: Summary["relative_mae_reason"]): string {
  switch (reason) {
    case "no_matched_cells":
      return "No matched cells to compare";
    case "zero_baseline_mae":
      return "The baseline error is zero, so there is no ratio";
    case "ratio_unrepresentable":
      return "The error ratio cannot be represented";
    default:
      return "No comparison is available";
  }
}

export function reportVerdict(summary: Summary): string {
  if (summary.status === "insufficient_evidence") return "Not enough evidence to compare yet";
  const baseline = baselineLabel(summary.selection.baseline_period ?? 1, summary.frequency);
  switch (summary.final_comparison) {
    case "model_lower_mae":
      return `Lower error than the ${baseline}`;
    case "model_higher_mae":
      return `Higher error than the ${baseline}`;
    case "equal_mae":
      return `Same error as the ${baseline}`;
    default:
      return unavailableVerdict(summary.relative_mae_reason);
  }
}

// Interval coverage pooled over every partition, from the core's per-partition counts.
export function overallCoverage(coverage: readonly Coverage[]): { covered: number; cells: number; share: number | null } {
  const covered = coverage.reduce((total, item) => total + item.covered_cells, 0);
  const cells = coverage.reduce((total, item) => total + item.interval_cells, 0);
  return { covered, cells, share: cells > 0 ? covered / cells : null };
}
