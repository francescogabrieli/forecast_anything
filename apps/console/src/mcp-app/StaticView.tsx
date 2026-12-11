// The receipt view without a host: the same sheet, rendered from embedded data.
// Save as image uses a normal browser download; actions that need the assistant's
// host (Open in browser, the host-side save) are not offered here.

import { useMemo, useState } from "react";
import { Sheet } from "./Sheet";
import { buildDemoReceipt } from "./receipt/demo";
import { buildReportReceipt } from "./receipt/report";
import { overallCoverage } from "./receipt/verdict";
import { renderReceiptPng } from "./receipt/paint";
import { copyReceiptImage, saveReceiptImage } from "./receipt/save";
import type { StaticReceipt } from "./static-receipt";
import markup from "../../../../src/forecast_anything/mcp_adapter/icon.svg?raw";

export function StaticView({ receipt }: { receipt: StaticReceipt }) {
  const [status, setStatus] = useState<string>();
  const sheet = useMemo(() => {
    const report = buildReportReceipt(receipt.presentation, { status: "ready", origins: receipt.final_origins });
    if (!receipt.forecast) return report;
    const coverage = overallCoverage(receipt.presentation.summary.partition_interval_coverage).share;
    return buildDemoReceipt(report, receipt.forecast, receipt.recent_actuals ?? [], coverage);
  }, [receipt]);
  const render = () => renderReceiptPng(sheet, markup);
  const save = async () => {
    try {
      setStatus(await saveReceiptImage(undefined, sheet, await render()));
    } catch {
      setStatus("Saving the image failed here. Use a screenshot instead.");
    }
  };
  const copy = async () => setStatus(await copyReceiptImage(render));
  return (
    <main className="sheet-frame">
      <Sheet receipt={sheet} status={status} onSave={() => void save()} onCopy={() => void copy()} />
    </main>
  );
}
