// Receipt for a completed backtest report.

import type { BacktestForecastPage, BacktestPresentation } from "../../api/schema.generated";
import { buildChart, type BandPoint, type Point } from "./chart";
import { formatDateTime, formatPercent, formatRatio } from "./format";
import { baselineLabel, overallCoverage, reportVerdict, type Summary } from "./verdict";
import type { Receipt } from "./types";

export type Origins = BacktestForecastPage["origins"];
export type ForecastDetail = { status: "loading" } | { status: "unavailable" } | { status: "ready"; origins: Origins };

// Every scored period of the given origins, in time order. Each period shows
// its own model band, median and actual, so origins that share a period
// stay visible rather than being averaged.
export function reportSamples(origins: Origins) {
  const cells = origins
    .flatMap(origin => origin.cells.map(cell => ({ cell, ordinal: origin.ordinal, t: Date.parse(cell.timestamp) })))
    .sort((a, b) => a.t - b.t || a.ordinal - b.ordinal);
  const actual: Point[] = cells.flatMap(({ cell, t }) => (cell.actual == null ? [] : [{ t, v: cell.actual }]));
  const band = cells.map(({ cell, t }): BandPoint | null =>
    cell.model_q10 == null || cell.model_q90 == null ? null : { t, lower: cell.model_q10, upper: cell.model_q90 },
  );
  const median = cells.map(({ cell, t }): Point | null => {
    const v = cell.model_median ?? cell.model_point;
    return v == null ? null : { t, v };
  });
  return { actual, band, median };
}

function partitionRows(summary: Summary): string[][] {
  return summary.partitions.map(score => {
    const coverage = summary.partition_interval_coverage.find(item => item.partition === score.partition);
    const cover =
      coverage && coverage.interval_cells > 0
        ? `${formatPercent(coverage.interval_coverage)} (${coverage.covered_cells} of ${coverage.interval_cells})`
        : "no scored cells";
    return [
      score.partition.charAt(0).toUpperCase() + score.partition.slice(1),
      String(score.planned),
      String(score.evaluated),
      String((score.excluded ?? 0) + (score.failed ?? 0) + (score.insufficient ?? 0)),
      formatRatio(score.relative_mae),
      cover,
    ];
  });
}

function provenance(summary: Summary) {
  const selection = summary.selection;
  const unscored = (summary.unscored_origins ?? []).map(
    item => `${item.count} ${item.partition} ${item.status}${item.reason_code ? ` (${item.reason_code})` : ""}`,
  );
  const leads = summary.scored_lead_steps ?? [];
  return [
    { label: "Source", value: `${summary.source_id}, revision ${summary.source_revision}` },
    { label: "Model", value: selection.provider },
    { label: "Baseline", value: `${baselineLabel(selection.baseline_period ?? 1, summary.frequency)} (seasonal_naive)` },
    { label: "Horizon", value: `${selection.horizon} ${selection.horizon === 1 ? "step" : "steps"} at ${summary.frequency}` },
    {
      label: "Scored lead steps",
      value: leads.length ? `${leads.join(", ")} (1 is the next period)` : "none",
    },
    { label: "Captured", value: formatDateTime(summary.captured_at) },
    { label: "Not scored", value: unscored.length ? unscored.join("; ") : "none" },
  ];
}

export function buildReportReceipt(presentation: BacktestPresentation, detail: ForecastDetail): Receipt {
  const summary = presentation.summary;
  const coverage = overallCoverage(summary.partition_interval_coverage);
  const samples = detail.status === "ready" ? reportSamples(detail.origins) : null;
  const emptyText =
    detail.status === "loading"
      ? "Loading the forecast detail…"
      : detail.status === "unavailable"
        ? "The forecast detail is not available in this host. The verdict and table still apply."
        : "No scored final origins to chart.";
  return {
    kind: "report",
    verdict: reportVerdict(summary),
    recordLabel: "Report ID",
    recordId: summary.report_id,
    blocks: [
      {
        kind: "figures",
        items: [
          {
            value: formatRatio(summary.relative_mae),
            label: "Relative MAE, final partition: model error over baseline error. Below 1 favours the model.",
          },
          {
            value: formatPercent(coverage.share),
            label: `Inside the 10–90% band, overall. Nominal coverage is 80%; ${coverage.covered} of ${coverage.cells} scored periods.`,
          },
        ],
      },
      { kind: "section", title: "Forecast against actuals" },
      {
        kind: "chart",
        caption: {
          label: "Fig. 1",
          text: "Final partition, one point per scored period. Blue dots: actual values. Shaded band: model 10–90%. Red line: model median.",
        },
        chart: samples ? buildChart({ actual: samples.actual, band: samples.band, median: samples.median }) : null,
        empty: emptyText,
      },
      { kind: "section", title: "Partitions" },
      {
        kind: "table",
        caption: {
          label: "Table 1",
          text: "Origins per partition. Excluded includes failed and insufficient-evidence origins.",
        },
        head: ["Partition", "Planned", "Evaluated", "Excluded", "Relative MAE", "Interval coverage"],
        rows: partitionRows(summary),
      },
      { kind: "section", title: "Provenance" },
      { kind: "facts", rows: provenance(summary) },
      { kind: "text", tone: "limit", text: summary.interpretation_limit },
    ],
  };
}
