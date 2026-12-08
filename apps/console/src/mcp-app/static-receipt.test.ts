import { describe, expect, it } from "vitest";
import type { BacktestForecastPage, BacktestPresentation } from "../api/schema.generated";
import reportPage1 from "./fixtures/report-forecasts-page-1.json";
import reportPage2 from "./fixtures/report-forecasts-page-2.json";
import report from "./fixtures/report-presentation.json";
import { EMBED_ID, STATIC_SCHEMA, readStaticReceipt } from "./static-receipt";

const origins = [...(reportPage1 as unknown as BacktestForecastPage).origins, ...(reportPage2 as unknown as BacktestForecastPage).origins];
const payload = { schema_version: STATIC_SCHEMA, kind: "report", presentation: report as unknown as BacktestPresentation, final_origins: origins };

// A page as the demo writes it: the embedded JSON is the only data the view reads.
function pageWith(text: string | null): Document {
  const page = document.implementation.createHTMLDocument("receipt");
  if (text !== null) {
    const node = page.createElement("script");
    node.type = "application/json";
    node.id = EMBED_ID;
    node.textContent = text;
    page.body.append(node);
  }
  return page;
}

describe("readStaticReceipt", () => {
  it("is absent on a page without embedded data, so the MCP view runs", () => {
    expect(readStaticReceipt(pageWith(null))).toEqual({ kind: "absent" });
  });

  it("reads the presentation and the final forecast pages", () => {
    const result = readStaticReceipt(pageWith(JSON.stringify(payload)));
    if (result.kind !== "ready") throw new Error(`expected ready, got ${result.kind}`);
    expect(result.receipt.presentation.summary.report_id).toBe("report-7f3a9c21e04b8d52a61c");
    expect(result.receipt.final_origins).toHaveLength(origins.length);
  });

  it("rejects text that is not JSON, a foreign schema, or a malformed page list", () => {
    expect(readStaticReceipt(pageWith("{not json"))).toEqual({ kind: "invalid" });
    expect(readStaticReceipt(pageWith(JSON.stringify({ ...payload, schema_version: "other" })))).toEqual({ kind: "invalid" });
    expect(readStaticReceipt(pageWith(JSON.stringify({ ...payload, final_origins: "x" })))).toEqual({ kind: "invalid" });
  });
});
