import { useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import { useApp } from "@modelcontextprotocol/ext-apps/react";
import type { App } from "@modelcontextprotocol/ext-apps";
import type { BacktestForecastPage, BacktestPresentation, ForecastPresentation, QuestionPresentation } from "../api/schema.generated";
import { buildQuestionReceipt, buildRunReceipt } from "./receipt/run";
import { buildReportReceipt, type ForecastDetail, type Origins } from "./receipt/report";
import { renderReceiptPng } from "./receipt/paint";
import type { Receipt } from "./receipt/types";
import { Sheet } from "./Sheet";
import markup from "../../../../src/forecast_anything/mcp_adapter/icon.svg?raw";
import "./receipt.css";

type ViewData = {
  kind: "run" | "question" | "report";
  browser_link: { url: string; workspace_id: string; resource_id: string } | null;
  presentation: ForecastPresentation | QuestionPresentation | BacktestPresentation | null;
};

// Detail reads go through the host channel, as the view has always done. The
// core validates each call; the view never holds the workspace credential.
async function callTool<T>(app: App, name: string, args: Record<string, unknown>): Promise<T> {
  const result = await app.callServerTool({ name, arguments: args });
  const envelope = result.structuredContent as { ok?: boolean; data?: T } | undefined;
  if (!envelope?.ok || envelope.data === undefined) throw new Error("unavailable");
  return envelope.data;
}

// Every final-partition page, bounded by the origin count the report states.
async function loadFinalOrigins(app: App, backtestId: string, expected: number): Promise<Origins> {
  const origins: Origins = [];
  let offset = 0;
  for (let page = 0; page < 20 && origins.length < expected; page += 1) {
    const value = await callTool<BacktestForecastPage>(app, "get_backtest_forecasts", { backtest_id: backtestId, partition: "final", offset, limit: 10 });
    origins.push(...value.origins);
    if (value.next_offset == null || value.origins.length === 0) break;
    offset = value.next_offset;
  }
  return origins;
}

function buildReceipt(value: ViewData, detail: ForecastDetail): Receipt | undefined {
  if (!value.presentation) return undefined;
  if (value.kind === "report") return buildReportReceipt(value.presentation as BacktestPresentation, detail);
  if (value.kind === "run") return buildRunReceipt(value.presentation as ForecastPresentation);
  return buildQuestionReceipt(value.presentation as QuestionPresentation);
}

function safeFileName(receipt: Receipt): string {
  const id = receipt.recordId.replace(/[^A-Za-z0-9_-]/g, "").slice(0, 40) || "record";
  return `forecast-anything-${receipt.kind}-${id}.png`;
}

function View() {
  const [value, setValue] = useState<ViewData>();
  const [failed, setFailed] = useState(false);
  const [detail, setDetail] = useState<ForecastDetail>({ status: "loading" });
  const [status, setStatus] = useState<string>();
  const { app, error } = useApp({ appInfo: { name: "Forecast Anything", version: "1.0.0" }, capabilities: {}, onAppCreated: bridge => {
    bridge.ontoolresult = async result => {
      const envelope = result.structuredContent as { ok?: boolean; data?: ViewData } | undefined;
      // A null presentation is a valid "too large" result; the view says so.
      if (envelope?.ok && envelope.data) setValue(envelope.data);
      else setFailed(true);
    };
    bridge.ontoolcancelled = () => setFailed(true);
  } });

  useEffect(() => {
    if (!app || value?.kind !== "report" || !value.presentation) return;
    const report = value.presentation as BacktestPresentation;
    const expected = report.summary.partitions.find(item => item.partition === "final")?.evaluated ?? 0;
    let active = true;
    setDetail({ status: "loading" });
    loadFinalOrigins(app, report.summary.backtest_id, expected)
      .then(origins => { if (active) setDetail({ status: "ready", origins }); })
      .catch(() => { if (active) setDetail({ status: "unavailable" }); });
    return () => { active = false; };
  }, [app, value]);

  const receipt = useMemo(() => (value ? buildReceipt(value, detail) : undefined), [value, detail]);

  if (error || failed) return <main className="sheet-frame"><p role="alert" className="notice">This view is not available here. The text summary in the assistant's reply has the same facts.</p></main>;
  if (!app || !value) return <main className="sheet-frame"><p role="status" className="notice">Loading the receipt…</p></main>;
  if (!receipt) return <main className="sheet-frame"><p role="status" className="notice">This record is too large to show in the view. Use the text summary in the assistant's reply{value.browser_link ? ", or open it in the browser." : "."}</p>{value.browser_link && <button type="button" className="quiet" onClick={() => void app.openLink({ url: value.browser_link!.url })}>Open in browser</button>}</main>;

  const exportImage = async () => renderReceiptPng(receipt, markup);
  const save = async () => {
    try {
      const blob = await exportImage();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = safeFileName(receipt);
      document.body.append(anchor);
      anchor.click();
      anchor.remove();
      setTimeout(() => URL.revokeObjectURL(url), 2000);
      setStatus(`Download started: ${anchor.download}. If nothing downloads, this host blocks downloads; use Copy image or a screenshot.`);
    } catch {
      setStatus("Saving the image failed here. Use a screenshot instead.");
    }
  };
  const copy = async () => {
    try {
      if (typeof ClipboardItem === "undefined" || !navigator.clipboard?.write) throw new Error("unavailable");
      const blob = await exportImage();
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
      setStatus("Image copied.");
    } catch {
      setStatus("Copying images is not available in this host. Use Save as image or a screenshot.");
    }
  };

  return <main className="sheet-frame"><Sheet receipt={receipt} status={status} onSave={() => void save()} onCopy={() => void copy()} onOpenBrowser={value.browser_link ? () => void app.openLink({ url: value.browser_link!.url }) : undefined} /></main>;
}

createRoot(document.getElementById("root")!).render(<View />);
