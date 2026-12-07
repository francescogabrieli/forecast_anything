// The receipt is one document in blocks. The sheet and the exported PNG both
// render these blocks, so the screen and the image cannot disagree.

import type { ChartGeometry } from "./chart";

export type Caption = { label: string; text: string };

export type Block =
  | { kind: "figures"; items: { value: string; label: string }[] }
  | { kind: "section"; title: string }
  | { kind: "text"; text: string; tone: "body" | "limit" | "status" }
  | { kind: "facts"; rows: { label: string; value: string }[] }
  | { kind: "table"; caption: Caption; head: string[]; rows: string[][] }
  | { kind: "chart"; caption: Caption; chart: ChartGeometry | null; empty: string };

export type Receipt = {
  kind: "report" | "run" | "question";
  verdict: string;
  recordLabel: string;
  recordId: string;
  blocks: Block[];
};
