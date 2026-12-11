import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { BacktestForecastPage, BacktestPresentation, ForecastPresentation } from "../api/schema.generated";
import reportPage1 from "./fixtures/report-forecasts-page-1.json";
import reportPage2 from "./fixtures/report-forecasts-page-2.json";
import report from "./fixtures/report-presentation.json";
import run from "./fixtures/run-presentation.json";
import { StaticView } from "./StaticView";
import type { StaticReceipt } from "./static-receipt";

// The canvas renderer needs a real browser; the view's own logic is what is under test.
vi.mock("./receipt/paint", () => ({
  renderReceiptPng: vi.fn(async () => new Blob([new Uint8Array([137, 80, 78, 71])], { type: "image/png" })),
}));

const origins = [...(reportPage1 as unknown as BacktestForecastPage).origins, ...(reportPage2 as unknown as BacktestForecastPage).origins];
const receipt: StaticReceipt = {
  schema_version: "forecast-anything-static-receipt-v1",
  kind: "report",
  presentation: report as unknown as BacktestPresentation,
  final_origins: origins,
};

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("renders the verdict, figures and table from the embedded data alone", () => {
  render(<StaticView receipt={receipt} />);
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Lower error than the weekly seasonal baseline");
  expect(screen.getByText("0.71", { selector: "p.figure-value" })).toBeVisible();
  expect(screen.getByRole("img", { name: /Final partition, one point per scored period/ })).toBeVisible();
  expect(screen.getByRole("table")).toHaveTextContent("82% (9 of 11)");
});

it("leads with the next days when the demo issued a forecast", () => {
  render(<StaticView receipt={{ ...receipt, forecast: run as unknown as ForecastPresentation }} />);
  const headings = screen.getAllByRole("heading", { level: 2 }).map(node => node.textContent);
  expect(headings[0]).toMatch(/^Next \d+ days$/);
  expect(headings[1]).toBe("How it did on past days");
  expect(screen.getAllByRole("table")[0]).toHaveTextContent("1.04M to 1.2M");
});

it("offers no action that needs the assistant's host", () => {
  render(<StaticView receipt={receipt} />);
  expect(screen.queryByRole("button", { name: "Open in browser" })).toBeNull();
  expect(screen.getByRole("button", { name: "Save as image" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Copy image" })).toBeVisible();
});

it("saves the image through a normal browser download", async () => {
  const createObjectURL = vi.fn(() => "blob:static-receipt");
  vi.stubGlobal("URL", Object.assign(URL, { createObjectURL, revokeObjectURL: vi.fn() }));
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => undefined);

  render(<StaticView receipt={receipt} />);
  fireEvent.click(screen.getByRole("button", { name: "Save as image" }));

  expect(await screen.findByText(/^Browser download requested for forecast-anything-report-/)).toBeVisible();
  expect(createObjectURL).toHaveBeenCalledTimes(1);
  expect(click).toHaveBeenCalledTimes(1);
});
