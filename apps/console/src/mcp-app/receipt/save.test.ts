import { describe, expect, it, vi } from "vitest";
import { MAX_IMAGE_BYTES, blobToBase64, copyReceiptImage, receiptFileName, saveReceiptImage, type SaveHost } from "./save";
import type { Receipt } from "./types";

const receipt: Receipt = {
  kind: "report",
  verdict: "Lower error than the weekly seasonal baseline",
  recordLabel: "Report",
  recordId: "a1b2c3d4e5f6abc",
  blocks: [],
};
const SAVED = "forecast-anything-report-a1b2c3d4e5f6.png";
// The first four bytes of a PNG signature, which base64-encode to "iVBORw==".
const png = () => new Blob([new Uint8Array([137, 80, 78, 71])], { type: "image/png" });

type Capabilities = { downloadFile?: object; serverTools?: object };

function fakeHost(
  capabilities: Capabilities,
  handlers: {
    downloadFile?: () => Promise<{ isError?: boolean }>;
    callServerTool?: () => Promise<{ structuredContent?: unknown }>;
  } = {},
) {
  const downloadFile = vi.fn(handlers.downloadFile ?? (async () => ({})));
  const callServerTool = vi.fn(handlers.callServerTool ?? (async () => ({ structuredContent: undefined })));
  const app = { getHostCapabilities: () => capabilities, downloadFile, callServerTool } as unknown as SaveHost;
  return { app, downloadFile, callServerTool };
}

describe("receiptFileName", () => {
  it("uses the kind and the first 12 identifier characters the adapter also uses", () => {
    expect(receiptFileName(receipt)).toBe(SAVED);
  });

  it("drops every character outside letters, digits, underscore and hyphen", () => {
    expect(receiptFileName({ ...receipt, recordId: "run-9/../x" })).toBe("forecast-anything-report-run-9x.png");
  });
});

describe("blobToBase64", () => {
  it("encodes large blobs without losing bytes", async () => {
    const bytes = new Uint8Array(100_000).map((_, index) => index % 251);
    const encoded = await blobToBase64(new Blob([bytes]));
    const decoded = Uint8Array.from(atob(encoded), char => char.charCodeAt(0));
    expect(decoded).toEqual(bytes);
  });
});

describe("saveReceiptImage", () => {
  it("hands the PNG to the host download method when the host advertises it", async () => {
    const { app, downloadFile, callServerTool } = fakeHost({ downloadFile: {} });
    const browserDownload = vi.fn();

    const status = await saveReceiptImage(app, receipt, png(), browserDownload);

    expect(downloadFile).toHaveBeenCalledWith({
      contents: [{ type: "resource", resource: { uri: `file:///${SAVED}`, mimeType: "image/png", blob: "iVBORw==" } }],
    });
    expect(status).toBe(`Sent ${SAVED} to the host to save. If no file appears, take a screenshot instead.`);
    expect(callServerTool).not.toHaveBeenCalled();
    expect(browserDownload).not.toHaveBeenCalled();
  });

  it("reports a host that cancels or denies the download without trying anything else", async () => {
    const { app, callServerTool } = fakeHost(
      { downloadFile: {}, serverTools: {} },
      { downloadFile: async () => ({ isError: true }) },
    );
    const browserDownload = vi.fn();

    const status = await saveReceiptImage(app, receipt, png(), browserDownload);

    expect(status).toBe("Not saved: the host cancelled or denied the download.");
    expect(callServerTool).not.toHaveBeenCalled();
    expect(browserDownload).not.toHaveBeenCalled();
  });

  it("falls back to the save tool when the download method does not answer", async () => {
    const { app, callServerTool } = fakeHost(
      { downloadFile: {}, serverTools: {} },
      {
        downloadFile: async () => {
          throw new Error("timeout");
        },
        callServerTool: async () => ({
          structuredContent: { ok: true, data: { file_name: SAVED, folder: "Downloads" } },
        }),
      },
    );

    const status = await saveReceiptImage(app, receipt, png(), vi.fn());

    expect(callServerTool).toHaveBeenCalledWith({
      name: "save_receipt_image",
      arguments: { kind: "report", record_id: "a1b2c3d4e5f6abc", png_base64: "iVBORw==" },
    });
    expect(status).toBe(`Saved to Downloads as ${SAVED}.`);
  });

  it("names the adapter's error code when the save tool refuses the image", async () => {
    const { app } = fakeHost(
      { serverTools: {} },
      { callServerTool: async () => ({ structuredContent: { ok: false, code: "invalid_image" } }) },
    );

    expect(await saveReceiptImage(app, receipt, png(), vi.fn())).toBe(
      "Saving failed here (invalid_image). Use a screenshot instead.",
    );
  });

  it("reports a failed tool call without claiming success", async () => {
    const { app } = fakeHost(
      { serverTools: {} },
      {
        callServerTool: async () => {
          throw new Error("disconnected");
        },
      },
    );

    expect(await saveReceiptImage(app, receipt, png(), vi.fn())).toBe("Saving failed here. Use a screenshot instead.");
  });

  it("uses a browser download only when neither host route exists, and never says it saved", async () => {
    const { app, downloadFile, callServerTool } = fakeHost({});
    const browserDownload = vi.fn();

    const status = await saveReceiptImage(app, receipt, png(), browserDownload);

    expect(browserDownload).toHaveBeenCalledWith(expect.any(Blob), SAVED);
    expect(status).toBe(
      `Browser download requested for ${SAVED}. If no file appears, this host blocks downloads; take a screenshot instead.`,
    );
    expect(status).not.toMatch(/started|Saved|saved to/);
    expect(downloadFile).not.toHaveBeenCalled();
    expect(callServerTool).not.toHaveBeenCalled();
  });

  it("refuses an image above the adapter's cap before any host call", async () => {
    const { app, downloadFile, callServerTool } = fakeHost({ downloadFile: {}, serverTools: {} });
    const oversized = new Blob([new Uint8Array(MAX_IMAGE_BYTES + 1)], { type: "image/png" });

    const status = await saveReceiptImage(app, receipt, oversized, vi.fn());

    expect(status).toBe("The image is too large to save from this view. Use a screenshot instead.");
    expect(downloadFile).not.toHaveBeenCalled();
    expect(callServerTool).not.toHaveBeenCalled();
  });

  it("uses only the browser download when there is no host (the static receipt file)", async () => {
    const browserDownload = vi.fn();

    const status = await saveReceiptImage(undefined, receipt, png(), browserDownload);

    expect(browserDownload).toHaveBeenCalledWith(expect.any(Blob), SAVED);
    expect(status).toMatch(new RegExp(`^Browser download requested for ${SAVED}\\.`));
  });
});

describe("copyReceiptImage", () => {
  it("reports that copying is unavailable when the browser has no clipboard image support", async () => {
    vi.stubGlobal("ClipboardItem", undefined);
    const render = vi.fn(async () => png());

    const status = await copyReceiptImage(render);

    expect(status).toBe("Copying images is not available here. Use Save as image or a screenshot.");
    vi.unstubAllGlobals();
  });

  it("copies the rendered image when the clipboard accepts it", async () => {
    const write = vi.fn(async () => undefined);
    class FakeClipboardItem {
      constructor(public items: Record<string, Blob>) {}
    }
    vi.stubGlobal("ClipboardItem", FakeClipboardItem);
    Object.defineProperty(navigator, "clipboard", { value: { write }, configurable: true });

    const status = await copyReceiptImage(async () => png());

    expect(status).toBe("Image copied.");
    expect(write).toHaveBeenCalledTimes(1);
    vi.unstubAllGlobals();
  });
});
