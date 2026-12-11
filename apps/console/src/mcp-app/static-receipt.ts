// Static mode: the receipt file written by `forecast-anything demo` embeds its data
// in a <script type="application/json" id="fa-static-receipt"> element. When that
// element is present the view renders it without any MCP host.

import type { BacktestPresentation, ForecastPresentation } from "../api/schema.generated";
import type { Origins } from "./receipt/report";

export const STATIC_SCHEMA = "forecast-anything-static-receipt-v1";
export const EMBED_ID = "fa-static-receipt";

export type StaticReceipt = {
  schema_version: typeof STATIC_SCHEMA;
  kind: "report";
  presentation: BacktestPresentation;
  final_origins: Origins;
  // The forecast from the latest published day, when the demo could issue it.
  forecast?: ForecastPresentation;
  // The last published values that forecast saw, oldest first, for its chart.
  recent_actuals?: RecentActual[];
};

export type RecentActual = { timestamp: string; value: number | null };

export type EmbeddedReceipt = { kind: "absent" } | { kind: "invalid" } | { kind: "ready"; receipt: StaticReceipt };

export function readStaticReceipt(root: Document = document): EmbeddedReceipt {
  const node = root.getElementById(EMBED_ID);
  if (!node) return { kind: "absent" };
  try {
    const value = JSON.parse(node.textContent ?? "") as Partial<StaticReceipt> | null;
    const presentation = value?.presentation as { schema_version?: string } | undefined;
    const forecast = value?.forecast as { schema_version?: string; points?: unknown } | undefined;
    if (
      value?.schema_version !== STATIC_SCHEMA ||
      value.kind !== "report" ||
      presentation?.schema_version !== "backtest-presentation-v1" ||
      !Array.isArray(value.final_origins) ||
      (forecast !== undefined && (forecast?.schema_version !== "forecast-presentation-v1" || !Array.isArray(forecast.points))) ||
      (value.recent_actuals !== undefined && !Array.isArray(value.recent_actuals))
    ) {
      return { kind: "invalid" };
    }
    return { kind: "ready", receipt: value as StaticReceipt };
  } catch {
    return { kind: "invalid" };
  }
}
