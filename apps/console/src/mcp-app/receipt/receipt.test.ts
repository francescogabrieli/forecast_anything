import { describe, expect, it } from "vitest";
import type { BacktestForecastPage, BacktestPresentation, ForecastPresentation, QuestionPresentation } from "../../api/schema.generated";
import question from "../fixtures/question-presentation.json";
import reportPage1 from "../fixtures/report-forecasts-page-1.json";
import reportPage2 from "../fixtures/report-forecasts-page-2.json";
import report from "../fixtures/report-presentation.json";
import run from "../fixtures/run-presentation.json";
import { buildChart } from "./chart";
import { buildQuestionReceipt, buildRunReceipt } from "./run";
import { buildReportReceipt, reportSamples } from "./report";
import type { Block } from "./types";

const reportPresentation = report as unknown as BacktestPresentation;
const runPresentation = run as unknown as ForecastPresentation;
const origins = [...(reportPage1 as unknown as BacktestForecastPage).origins, ...(reportPage2 as unknown as BacktestForecastPage).origins];
const plot = { left: 64, top: 14, right: 628, bottom: 262 };

function block<K extends Block["kind"]>(blocks: Block[], kind: K): Extract<Block, { kind: K }> {
  const found = blocks.find((item): item is Extract<Block, { kind: K }> => item.kind === kind);
  if (!found) throw new Error(`missing ${kind}`);
  return found;
}

describe("buildChart", () => {
  it("has nothing to draw without values", () => {
    expect(buildChart({})).toBeNull();
  });

  it("keeps every point and band inside the plot box", () => {
    const chart = buildChart({
      actual: [{ t: Date.parse("2026-10-01T00:00:00Z"), v: 1_000_000 }, { t: Date.parse("2026-10-05T00:00:00Z"), v: 1_200_000 }],
      band: [{ t: Date.parse("2026-10-01T00:00:00Z"), lower: 900_000, upper: 1_100_000 }, { t: Date.parse("2026-10-05T00:00:00Z"), lower: 1_000_000, upper: 1_300_000 }],
      cutoff: Date.parse("2026-10-03T00:00:00Z"),
    });
    expect(chart).not.toBeNull();
    const inside = ([x, y]: [number, number]) => x >= plot.left && x <= plot.right && y >= plot.top && y <= plot.bottom;
    chart!.actual.forEach(point => expect(inside(point)).toBe(true));
    chart!.bands.flat().forEach(point => expect(inside(point)).toBe(true));
    expect(chart!.cutoffX).toBeGreaterThan(plot.left);
    expect(chart!.cutoffX).toBeLessThan(plot.right);
    expect(chart!.yTicks).toHaveLength(5);
    expect(chart!.xTicks).toHaveLength(4);
  });

  it("breaks a band where a period has no interval, and draws a lone period as a bar", () => {
    const t = (day: number) => Date.parse(`2026-10-0${day}T00:00:00Z`);
    const chart = buildChart({
      band: [
        { t: t(1), lower: 1, upper: 2 },
        { t: t(2), lower: 1, upper: 2 },
        null,
        { t: t(4), lower: 1, upper: 2 },
      ],
    });
    expect(chart!.bands).toHaveLength(2);
    expect(chart!.bands[0]).toHaveLength(4);
    expect(chart!.bands[1]).toHaveLength(4);
  });
});

describe("reportSamples", () => {
  it("orders the scored periods in time and keeps the model interval for each", () => {
    const samples = reportSamples(origins);
    expect(samples.actual).toHaveLength(11);
    expect(samples.band.every(item => item !== null)).toBe(true);
    const times = samples.actual.map(point => point.t);
    expect([...times].sort((a, b) => a - b)).toEqual(times);
  });
});

describe("buildReportReceipt", () => {
  const receipt = buildReportReceipt(reportPresentation, { status: "ready", origins });

  it("answers in one sentence and two figures", () => {
    expect(receipt.verdict).toBe("Lower error than the weekly seasonal baseline");
    const figures = block(receipt.blocks, "figures");
    expect(figures.items.map(item => item.value)).toEqual(["0.71", "83%"]);
    expect(figures.items[1].label).toContain("Nominal coverage is 80%");
  });

  it("charts the final partition, lists every partition, and keeps the honesty line", () => {
    const chart = block(receipt.blocks, "chart");
    expect(chart.chart).not.toBeNull();
    expect(chart.chart!.actual).toHaveLength(11);
    expect(chart.caption.label).toBe("Fig. 1");
    const table = block(receipt.blocks, "table");
    expect(table.rows.map(row => row[0])).toEqual(["Exploration", "Selection", "Final"]);
    expect(table.rows[2]).toEqual(["Final", "12", "11", "1", "0.71", "82% (9 of 11)"]);
    expect(block(receipt.blocks, "text")).toEqual({
      kind: "text",
      tone: "limit",
      text: reportPresentation.summary.interpretation_limit,
    });
  });

  it("states the provenance in plain English", () => {
    const facts = block(receipt.blocks, "facts").rows;
    expect(facts.find(row => row.label === "Baseline")?.value).toBe("weekly seasonal baseline (seasonal_naive)");
    expect(facts.find(row => row.label === "Not scored")?.value).toBe("1 final excluded (missing_actuals)");
    expect(receipt.recordId).toBe(reportPresentation.summary.report_id);
  });

  it("says why the chart is empty while the detail is loading or unavailable", () => {
    const loading = block(buildReportReceipt(reportPresentation, { status: "loading" }).blocks, "chart");
    expect(loading.chart).toBeNull();
    expect(loading.empty).toMatch(/Loading/);
    const unavailable = block(buildReportReceipt(reportPresentation, { status: "unavailable" }).blocks, "chart");
    expect(unavailable.empty).toMatch(/not available in this host/);
  });
});

describe("buildRunReceipt", () => {
  const receipt = buildRunReceipt(runPresentation);

  it("gives the first period, its range and the baseline as figures", () => {
    expect(receipt.verdict).toBe("Forecast for Nov 8, 2026 to Nov 10, 2026");
    const figures = block(receipt.blocks, "figures").items;
    expect(figures.map(item => item.value)).toEqual(["1.1M", "1.02M to 1.18M", "1.07M"]);
  });

  it("flags periods that had started before issue, without scoring them", () => {
    const rows = block(receipt.blocks, "table").rows;
    expect(rows[0][4]).toBe("Started before issue, not scored");
    expect(rows[1][4]).toBe("");
    expect(block(receipt.blocks, "chart").chart!.flagged).toHaveLength(1);
  });

  it("shows the issue time, model revision and baseline provider", () => {
    const facts = block(receipt.blocks, "facts").rows;
    expect(facts.find(row => row.label === "Issued")?.value).toMatch(/Nov 8, 2026.*00:00 UTC/);
    expect(facts.find(row => row.label === "Model revision")?.value).toBe("timestral-pinned-2026.10");
    expect(facts.find(row => row.label === "Baseline")?.value).toBe("seasonal_naive");
  });

  it("does not invent a band when the model gives none", () => {
    const point = { ...runPresentation, points: runPresentation.points.map(item => ({ ...item, quantiles: {} })) };
    const figures = block(buildRunReceipt(point).blocks, "figures").items;
    expect(figures[1].value).toBe("—");
  });
});

describe("buildQuestionReceipt", () => {
  it("uses the question title and lists its linked results", () => {
    const receipt = buildQuestionReceipt(question as unknown as QuestionPresentation);
    expect(receipt.verdict).toBe("Daily units sold, next week");
    const facts = block(receipt.blocks, "facts").rows;
    expect(facts.find(row => row.label === "Linked results")?.value).toContain("run-6d2b");
    expect(facts.find(row => row.label === "Notifications")?.value).toBe("active");
  });
});
