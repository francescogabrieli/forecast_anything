// The demo receipt: the forecast for the days ahead, then the backtest that says
// how far to trust it. Both parts read the core's own presentations; the view
// adds no number of its own.

import type { ForecastPresentation } from "../../api/schema.generated";
import type { RecentActual } from "../static-receipt";
import { buildChart, type BandPoint, type Point } from "./chart";
import { formatCount, formatDate, formatDateTime, formatPercent } from "./format";
import type { Block, Receipt } from "./types";

type RunPoint = ForecastPresentation["points"][number];

function medianOf(point: RunPoint): number | null {
  return point.point ?? point.quantiles["0.5"] ?? null;
}

function rangeOf(point: RunPoint): string {
  const lower = point.quantiles["0.1"];
  const upper = point.quantiles["0.9"];
  return lower == null || upper == null ? "—" : `${formatCount(lower)} to ${formatCount(upper)}`;
}

// The model's periods that had not started at issue, in time order.
export function upcomingPoints(forecast: ForecastPresentation): RunPoint[] {
  return forecast.points
    .filter(point => point.node_id === forecast.primary_node_id && !point.started_before_issue)
    .sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
}

// Fig. 1 and Table 1 belong to the forecast, so the backtest's own captions move down one.
function renumber(block: Block): Block {
  if (block.kind !== "chart" && block.kind !== "table") return block;
  const label = block.caption.label.replace(/^(Fig\.|Table) (\d+)$/, (_, kind: string, n: string) => `${kind} ${Number(n) + 1}`);
  return { ...block, caption: { ...block.caption, label } };
}

function nextBlocks(forecast: ForecastPresentation, recent: readonly RecentActual[], coverage: string): Block[] {
  const points = upcomingPoints(forecast);
  if (points.length === 0) {
    return [
      { kind: "section", title: "Next days" },
      { kind: "text", tone: "body", text: "No period after the issue time was forecast. The backtest below still applies." },
    ];
  }
  const at = (point: RunPoint) => Date.parse(point.timestamp);
  const first = points[0];
  const actual = recent.flatMap((row): Point[] => (row.value == null ? [] : [{ t: Date.parse(row.timestamp), v: row.value }]));
  const baseline = new Map<number, number>();
  for (const point of forecast.points) {
    if (point.node_id === forecast.baseline_node_id && point.point != null) baseline.set(at(point), point.point);
  }
  const chart = buildChart({
    actual,
    band: points.map((point): BandPoint | null => {
      const lower = point.quantiles["0.1"];
      const upper = point.quantiles["0.9"];
      return lower == null || upper == null ? null : { t: at(point), lower, upper };
    }),
    median: points.map((point): Point | null => {
      const v = medianOf(point);
      return v == null ? null : { t: at(point), v };
    }),
    baseline: points.map((point): Point | null => {
      const v = baseline.get(at(point));
      return v == null ? null : { t: at(point), v };
    }),
    cutoff: Date.parse(forecast.as_of),
  });
  const unit = first.unit;
  return [
    { kind: "section", title: `Next ${points.length} days` },
    {
      kind: "figures",
      items: [
        { value: formatCount(medianOf(first)), label: `Median for ${formatDate(first.timestamp)}, ${unit}. Its 10–90% band: ${rangeOf(first)}.` },
        {
          value: coverage,
          label: `Of past days in the backtest below fell inside this model's 10–90% band. Nominal coverage is 80%.`,
        },
      ],
    },
    {
      kind: "chart",
      caption: {
        label: "Fig. 1",
        text: "Blue dots: the last published values the forecast saw. Red line: forecast median. Shaded band: 10–90%. Dashed line: weekly seasonal baseline. Red rule: issue time.",
      },
      chart,
      empty: "No forecast values to chart.",
    },
    {
      kind: "table",
      caption: { label: "Table 1", text: `Daily forecast in ${unit}, UTC days. Days already under way at issue are left out.` },
      head: ["Day", "Median", "10–90% band"],
      rows: points.map(point => [formatDate(point.timestamp), formatCount(medianOf(point)), rangeOf(point)]),
    },
    {
      kind: "text",
      tone: "body",
      text: `Issued ${formatDateTime(forecast.as_of)} from the latest published day, by the same model, horizon and baseline as the backtest below.`,
    },
    { kind: "section", title: "How it did on past days" },
  ];
}

export function buildDemoReceipt(report: Receipt, forecast: ForecastPresentation, recent: readonly RecentActual[], coverage: number | null): Receipt {
  const [figures, ...rest] = report.blocks;
  return {
    ...report,
    blocks: [...nextBlocks(forecast, recent, formatPercent(coverage)), figures, ...rest.map(renumber)],
  };
}
