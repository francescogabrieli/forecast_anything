// Receipts for a single forecast run and for a saved question.

import type { ForecastPresentation, QuestionPresentation } from "../../api/schema.generated";
import { buildChart, type BandPoint, type Point } from "./chart";
import { formatCount, formatDate, formatDateTime, shortId } from "./format";
import type { Receipt } from "./types";

type RunPoint = ForecastPresentation["points"][number];

function medianOf(point: RunPoint): number | null {
  return point.point ?? point.quantiles["0.5"] ?? null;
}

// Only the provider's own 0.1 and 0.9 levels form the band. A band is never
// inferred from a point forecast.
function bandOf(point: RunPoint, t: number): BandPoint | null {
  const lower = point.quantiles["0.1"];
  const upper = point.quantiles["0.9"];
  return lower == null || upper == null ? null : { t, lower, upper };
}

function providerName(presentation: ForecastPresentation, node: string | null | undefined): string | null {
  const use = presentation.providers.find(item => item.node_id === node);
  return use?.actual_provider ?? null;
}

export function buildRunReceipt(presentation: ForecastPresentation): Receipt {
  const primaryNode = presentation.primary_node_id;
  const allPrimary = presentation.points.filter(point => point.node_id === primaryNode);
  const series = allPrimary[0]?.series_id;
  const primary = allPrimary
    .filter(point => point.series_id === series)
    .sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp));
  const withValue = primary.filter(point => medianOf(point) !== null);
  const baselineByTime = new Map<number, number>();
  for (const point of presentation.points) {
    if (point.node_id === presentation.baseline_node_id && point.series_id === series && point.point != null) {
      baselineByTime.set(Date.parse(point.timestamp), point.point);
    }
  }
  const at = (point: RunPoint) => Date.parse(point.timestamp);
  const modelUse = presentation.providers.find(item => item.node_id === primaryNode);
  const baselineProvider = providerName(presentation, presentation.baseline_node_id);
  const unit = primary[0]?.unit ?? "";
  const first = withValue[0];
  const last = withValue[withValue.length - 1];

  const chart = buildChart({
    ticks: [...new Set(primary.map(at))],
    band: primary.map(point => bandOf(point, at(point))),
    median: primary.map(point => {
      const v = medianOf(point);
      return v == null ? null : { t: at(point), v };
    }),
    baseline: primary.map(point => {
      const v = baselineByTime.get(at(point));
      return v == null ? null : { t: at(point), v };
    }),
    flagged: primary.flatMap((point): Point[] => {
      const v = medianOf(point);
      return point.started_before_issue && v != null ? [{ t: at(point), v }] : [];
    }),
    cutoff: Date.parse(presentation.as_of),
  });

  const lower = first?.quantiles["0.1"];
  const upper = first?.quantiles["0.9"];
  const baselineFirst = first ? baselineByTime.get(at(first)) : undefined;
  const verdict = !first
    ? "No point forecast is available"
    : first === last
      ? `Forecast for ${formatDate(first.timestamp)}`
      : `Forecast for ${formatDate(first.timestamp)} to ${formatDate(last.timestamp)}`;

  return {
    kind: "run",
    verdict,
    recordLabel: "Run ID",
    recordId: presentation.run_id,
    blocks: [
      {
        kind: "figures",
        items: [
          {
            value: formatCount(first ? medianOf(first) : null),
            label: first
              ? `${first.point != null ? "Point forecast" : "Median"}, ${unit}. Issued ${formatDateTime(presentation.as_of)}.`
              : "No point forecast",
          },
          {
            value: lower != null && upper != null ? `${formatCount(lower)} to ${formatCount(upper)}` : "—",
            label: "10–90% range for the first period, when the model gives one.",
          },
          {
            value: formatCount(baselineFirst ?? null),
            label: `Baseline${baselineProvider ? `, ${baselineProvider}` : ""}, for the first period.`,
          },
        ],
      },
      { kind: "section", title: "Forecast" },
      {
        kind: "chart",
        caption: {
          label: "Fig. 1",
          text: "Red line: median. Shaded band: 10–90% when the model gives one. Dashed line: baseline. Hollow dots: periods that had started before issue. Red rule: issue time.",
        },
        chart,
        empty: "No forecast values to chart.",
      },
      { kind: "section", title: "Points" },
      {
        kind: "table",
        caption: {
          label: "Table 1",
          text: `Forecast values in ${unit || "the series unit"}. Periods that had started before issue are shown for continuity and never scored.`,
        },
        head: ["Period", "Forecast", "10–90% range", "Baseline", "Flag"],
        rows: primary.map(point => {
          const lowerPoint = point.quantiles["0.1"];
          const upperPoint = point.quantiles["0.9"];
          const baselineValue = baselineByTime.get(at(point));
          return [
            formatDate(point.timestamp),
            formatCount(medianOf(point)),
            lowerPoint != null && upperPoint != null ? `${formatCount(lowerPoint)} to ${formatCount(upperPoint)}` : "—",
            formatCount(baselineValue ?? null),
            point.started_before_issue ? "Started before issue, not scored" : "",
          ];
        }),
      },
      { kind: "section", title: "Provenance" },
      {
        kind: "facts",
        rows: [
          { label: "Issued", value: formatDateTime(presentation.as_of) },
          { label: "Model", value: modelUse?.actual_provider ?? "not recorded" },
          { label: "Model revision", value: modelUse?.provider_revision ?? "not recorded" },
          { label: "Baseline", value: baselineProvider ?? "none in this forecast" },
          { label: "Graph", value: `${presentation.graph_id}, version ${presentation.graph_version}` },
          {
            label: "Snapshots",
            value: `${presentation.snapshot_ids.length}${presentation.snapshot_ids_truncated ? " or more" : ""}`,
          },
          { label: "State", value: presentation.state },
          {
            label: "Points",
            value: presentation.truncated
              ? `${presentation.points.length} of ${presentation.total_point_count} shown`
              : `${presentation.points.length} shown`,
          },
        ],
      },
      {
        kind: "text",
        tone: "limit",
        text: "An issued forecast is not an accuracy score. Accuracy comes only from recorded evaluations.",
      },
    ],
  };
}

export function buildQuestionReceipt(presentation: QuestionPresentation): Receipt {
  const { question } = presentation;
  const references = presentation.references.map(item => `${item.reference.target_type} ${shortId(item.reference.target_id)}`);
  return {
    kind: "question",
    verdict: question.title,
    recordLabel: "Question ID",
    recordId: question.question_id,
    blocks: [
      { kind: "section", title: "Question" },
      {
        kind: "facts",
        rows: [
          { label: "Meaning", value: question.revision.meaning },
          { label: "Horizon", value: `${question.revision.selection.horizon} steps` },
          { label: "Status", value: question.status },
          { label: "Notifications", value: question.muted ? "muted" : "active" },
          { label: "Priority", value: `${question.priority} (0 is highest)` },
          { label: "Linked results", value: references.length ? references.join(", ") : "none" },
          { label: "Recent updates", value: String(presentation.inbox_total_count) },
        ],
      },
    ],
  };
}
