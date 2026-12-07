// Saving the receipt PNG. Routes, in order:
//   1. the host's own download method (ui/download-file), when it advertises one;
//   2. the app-only save_receipt_image tool, which writes into Downloads through
//      the local adapter, when the host can proxy tool calls from the view;
//   3. an in-view browser download, which some hosts silently block. Its message
//      never claims a file was saved.

import type { App } from "@modelcontextprotocol/ext-apps";
import type { Receipt } from "./types";

// Matches the adapter's decoded cap (MAX_IMAGE_BYTES in receipt_image.py).
export const MAX_IMAGE_BYTES = 8 * 1024 * 1024;

export type SaveHost = Pick<App, "getHostCapabilities" | "downloadFile" | "callServerTool">;

type BrowserDownload = (png: Blob, fileName: string) => void;

type SavedEnvelope = {
  ok?: boolean;
  code?: string;
  data?: { file_name?: string; folder?: string };
};

// The name the adapter uses for the first save of a record: the kind, then the
// first 12 characters of the ID that are letters, digits, "_" or "-".
export function receiptFileName(receipt: Receipt): string {
  const id = receipt.recordId.replace(/[^A-Za-z0-9_-]/g, "").slice(0, 12) || "record";
  return `forecast-anything-${receipt.kind}-${id}.png`;
}

export async function blobToBase64(blob: Blob): Promise<string> {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let binary = "";
  // Chunked so a large image does not overflow the argument limit of fromCharCode.
  for (let offset = 0; offset < bytes.length; offset += 0x8000) {
    binary += String.fromCharCode(...bytes.subarray(offset, offset + 0x8000));
  }
  return btoa(binary);
}

export function downloadInBrowser(png: Blob, fileName: string): void {
  const url = URL.createObjectURL(png);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = fileName;
  document.body.append(anchor);
  anchor.click();
  anchor.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

// Returns the status line to show under the buttons.
export async function saveReceiptImage(
  app: SaveHost,
  receipt: Receipt,
  png: Blob,
  browserDownload: BrowserDownload = downloadInBrowser,
): Promise<string> {
  const fileName = receiptFileName(receipt);
  if (png.size > MAX_IMAGE_BYTES) {
    return "The image is too large to save from this view. Use a screenshot instead.";
  }
  const capabilities = app.getHostCapabilities();

  if (capabilities?.downloadFile) {
    try {
      const { isError } = await app.downloadFile({
        contents: [
          {
            type: "resource",
            resource: { uri: `file:///${fileName}`, mimeType: "image/png", blob: await blobToBase64(png) },
          },
        ],
      });
      return isError
        ? "Not saved: the host cancelled or denied the download."
        : `Sent ${fileName} to the host to save. If no file appears, take a screenshot instead.`;
    } catch {
      // The host did not answer the request; the next route may still work.
    }
  }

  if (capabilities?.serverTools) {
    try {
      const result = await app.callServerTool({
        name: "save_receipt_image",
        arguments: { kind: receipt.kind, record_id: receipt.recordId, png_base64: await blobToBase64(png) },
      });
      const envelope = result.structuredContent as SavedEnvelope | undefined;
      if (envelope?.ok && envelope.data?.file_name && envelope.data.folder) {
        return `Saved to ${envelope.data.folder} as ${envelope.data.file_name}.`;
      }
      return `Saving failed here (${envelope?.code ?? "unavailable"}). Use a screenshot instead.`;
    } catch {
      return "Saving failed here. Use a screenshot instead.";
    }
  }

  browserDownload(png, fileName);
  return `Browser download requested for ${fileName}. If no file appears, this host blocks downloads; take a screenshot instead.`;
}
