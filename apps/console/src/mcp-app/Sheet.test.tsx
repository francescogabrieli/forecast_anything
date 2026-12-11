import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import type { BacktestForecastPage, BacktestPresentation } from "../api/schema.generated";
import reportPage1 from "./fixtures/report-forecasts-page-1.json";
import reportPage2 from "./fixtures/report-forecasts-page-2.json";
import report from "./fixtures/report-presentation.json";
import { buildReportReceipt } from "./receipt/report";
import { Sheet } from "./Sheet";

const origins = [...(reportPage1 as unknown as BacktestForecastPage).origins, ...(reportPage2 as unknown as BacktestForecastPage).origins];
const receipt = buildReportReceipt(report as unknown as BacktestPresentation, { status: "ready", origins });

afterEach(() => {
  vi.restoreAllMocks();
});

it("renders the verdict, figures, chart and table in English", () => {
  render(<Sheet receipt={receipt} status={undefined} onSave={() => undefined} onCopy={() => undefined} />);
  expect(screen.getByRole("heading", { level: 1 })).toHaveTextContent("Lower error than the weekly seasonal baseline");
  expect(screen.getByText("0.71", { selector: "p.figure-value" })).toBeVisible();
  expect(screen.getByRole("img", { name: /Final partition, one point per scored period/ })).toBeVisible();
  expect(screen.getByRole("table")).toHaveTextContent("82% (9 of 11)");
  expect(screen.getByRole("button", { name: "Save as image" })).toBeVisible();
  expect(screen.getByRole("button", { name: "Copy image" })).toBeVisible();
  expect(document.body).not.toHaveTextContent(/Confronto|Partizione|Apri|Errori/);
});

it("names the project and links the repository on every receipt", () => {
  render(<Sheet receipt={receipt} status={undefined} onSave={() => undefined} onCopy={() => undefined} />);
  const link = screen.getByRole("link", { name: "github.com/francescogabrieli/forecast_anything" });
  expect(link).toHaveAttribute("href", "https://github.com/francescogabrieli/forecast_anything");
  expect(link.closest("p")).toHaveTextContent("Made with Forecast Anything");
});

it("copies the full report ID and confirms it", async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  render(<Sheet receipt={receipt} status={undefined} onSave={() => undefined} onCopy={() => undefined} />);
  fireEvent.click(screen.getByRole("button", { name: "Copy full ID" }));
  await waitFor(() => expect(writeText).toHaveBeenCalledWith(receipt.recordId));
  expect(await screen.findByText("Copied.")).toBeVisible();
});

it("shows the full ID when the host blocks the clipboard", async () => {
  Object.defineProperty(navigator, "clipboard", { value: { writeText: vi.fn().mockRejectedValue(new Error("blocked")) }, configurable: true });
  render(<Sheet receipt={receipt} status={undefined} onSave={() => undefined} onCopy={() => undefined} />);
  fireEvent.click(screen.getByRole("button", { name: "Copy full ID" }));
  expect(await screen.findByText(receipt.recordId, { selector: "code.full-id" })).toBeVisible();
});
