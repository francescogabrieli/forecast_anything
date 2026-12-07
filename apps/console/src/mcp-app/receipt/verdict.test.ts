import { describe, expect, it } from "vitest";
import type { BacktestPresentation } from "../../api/schema.generated";
import report from "../fixtures/report-presentation.json";
import { baselineLabel, overallCoverage, reportVerdict, type Summary } from "./verdict";

const summary = (report as unknown as BacktestPresentation).summary;

function withSummary(changes: Partial<Summary>): Summary {
  return { ...summary, ...changes };
}

describe("baselineLabel", () => {
  it("names the seasonal comparator from its period and cadence", () => {
    expect(baselineLabel(7, "1d")).toBe("weekly seasonal baseline");
    expect(baselineLabel(24, "1h")).toBe("daily seasonal baseline");
    expect(baselineLabel(1, "1d")).toBe("previous-period baseline");
    expect(baselineLabel(4, "1d")).toBe("seasonal baseline with period 4");
  });
});

describe("reportVerdict", () => {
  it("says whether the model error is lower than the weekly seasonal baseline", () => {
    expect(summary.final_comparison).toBe("model_lower_mae");
    expect(reportVerdict(summary)).toBe("Lower error than the weekly seasonal baseline");
  });

  it("states the opposite and equal cases plainly", () => {
    expect(reportVerdict(withSummary({ final_comparison: "model_higher_mae" }))).toBe("Higher error than the weekly seasonal baseline");
    expect(reportVerdict(withSummary({ final_comparison: "equal_mae" }))).toBe("Same error as the weekly seasonal baseline");
  });

  it("explains an unavailable ratio instead of inventing one", () => {
    const zero = withSummary({ final_comparison: "unavailable", relative_mae: null, relative_mae_reason: "zero_baseline_mae" });
    expect(reportVerdict(zero)).toBe("The baseline error is zero, so there is no ratio");
    const none = withSummary({ final_comparison: "unavailable", relative_mae: null, relative_mae_reason: "no_matched_cells" });
    expect(reportVerdict(none)).toBe("No matched cells to compare");
  });

  it("does not call a verdict when the evidence is insufficient", () => {
    expect(reportVerdict(withSummary({ status: "insufficient_evidence" }))).toBe("Not enough evidence to compare yet");
  });
});

describe("overallCoverage", () => {
  it("pools covered periods across partitions", () => {
    expect(overallCoverage(summary.partition_interval_coverage)).toEqual({ covered: 15, cells: 18, share: 15 / 18 });
  });

  it("has no share when nothing was scored", () => {
    expect(overallCoverage([])).toEqual({ covered: 0, cells: 0, share: null });
  });
});
