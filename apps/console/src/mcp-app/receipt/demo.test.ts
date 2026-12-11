import { describe, expect, it } from "vitest";
import type { BacktestForecastPage, BacktestPresentation, ForecastPresentation } from "../../api/schema.generated";
import reportPage1 from "../fixtures/report-forecasts-page-1.json";
import reportPage2 from "../fixtures/report-forecasts-page-2.json";
import report from "../fixtures/report-presentation.json";
import run from "../fixtures/run-presentation.json";
import { buildDemoReceipt, upcomingPoints } from "./demo";
import { buildReportReceipt } from "./report";

const origins = [...(reportPage1 as unknown as BacktestForecastPage).origins, ...(reportPage2 as unknown as BacktestForecastPage).origins];
const forecast = run as unknown as ForecastPresentation;
const recent = [
  { timestamp: "2026-11-06T00:00:00Z", value: 1_050_000 },
  { timestamp: "2026-11-07T00:00:00Z", value: null },
];
const base = buildReportReceipt(report as unknown as BacktestPresentation, { status: "ready", origins });

describe("buildDemoReceipt", () => {
  it("keeps only the model's periods that had not started at issue", () => {
    const points = upcomingPoints(forecast);
    expect(points.length).toBeGreaterThan(0);
    expect(points.every(point => point.node_id === "model" && !point.started_before_issue)).toBe(true);
    expect(points.map(point => point.timestamp)).toEqual([...points.map(point => point.timestamp)].sort());
  });

  it("leads with the next days, then the backtest under its own heading", () => {
    const receipt = buildDemoReceipt(base, forecast, recent, 0.78);
    const titles = receipt.blocks.flatMap(block => (block.kind === "section" ? [block.title] : []));
    const days = upcomingPoints(forecast).length;
    expect(titles.slice(0, 2)).toEqual([`Next ${days} days`, "How it did on past days"]);
    expect(receipt.verdict).toBe(base.verdict);
    expect(receipt.recordId).toBe(base.recordId);
  });

  it("states the backtest coverage and adds no number of its own", () => {
    const receipt = buildDemoReceipt(base, forecast, recent, 0.78);
    const [figures] = receipt.blocks.filter(block => block.kind === "figures");
    if (figures?.kind !== "figures") throw new Error("expected figures");
    expect(figures.items.map(item => item.value)).toEqual(["1.12M", "78%"]);
    const table = receipt.blocks.find(block => block.kind === "table");
    if (table?.kind !== "table") throw new Error("expected a table");
    expect(table.head).toEqual(["Day", "Median", "10–90% band"]);
    expect(table.rows[0]).toEqual(["Nov 9, 2026", "1.12M", "1.04M to 1.2M"]);
  });

  it("charts the published values it was given, skipping missing ones", () => {
    const receipt = buildDemoReceipt(base, forecast, recent, 0.78);
    const chart = receipt.blocks.find(block => block.kind === "chart");
    if (chart?.kind !== "chart" || !chart.chart) throw new Error("expected a chart");
    expect(chart.chart.actual).toHaveLength(1);
  });

  it("renumbers the backtest's figure and table after the forecast's", () => {
    const receipt = buildDemoReceipt(base, forecast, recent, 0.78);
    const labels = receipt.blocks.flatMap(block => (block.kind === "chart" || block.kind === "table" ? [block.caption.label] : []));
    expect(labels).toEqual(["Fig. 1", "Table 1", "Fig. 2", "Table 2"]);
  });

  it("says so when no period after issue was forecast", () => {
    const started = { ...forecast, points: forecast.points.map(point => ({ ...point, started_before_issue: true })) };
    const receipt = buildDemoReceipt(base, started, recent, 0.78);
    expect(receipt.blocks[0]).toEqual({ kind: "section", title: "Next days" });
    expect(receipt.blocks[1]).toMatchObject({ kind: "text", text: expect.stringContaining("No period after the issue time") });
  });
});
