// Draws a receipt to a canvas for "Save as image" and "Copy image". The layout
// runs twice: once to measure the height, then to draw. It reads the same blocks
// as the sheet, so the PNG carries the same numbers and wording.

import { MADE_WITH, REPO_LABEL } from "./brand";
import type { ChartGeometry } from "./chart";
import type { Block, Caption, Receipt } from "./types";

const WIDTH = 760;
const PAD = 52;
const CONTENT = WIDTH - PAD * 2;
const SCALE = 2;
const C = {
  paper: "#efe7d6",
  paperDeep: "#e6dcc6",
  ink: "#151310",
  inkSoft: "#4a443b",
  red: "#b8301c",
  blue: "#2140a8",
  hairline: "rgba(21, 19, 16, 0.25)",
};
// System stacks only: the view runs in a sandbox with no network or web fonts.
const SERIF = `"Iowan Old Style", "Palatino Linotype", Palatino, Georgia, serif`;
const MONO = `ui-monospace, Menlo, Consolas, "Liberation Mono", monospace`;
const DISPLAY = `Impact, "Franklin Gothic Condensed", "Arial Narrow", "Helvetica Neue", sans-serif`;
const display = (size: number) => `bold ${size}px ${DISPLAY}`;
const serif = (size: number, italic = false) => `${italic ? "italic " : ""}${size}px ${SERIF}`;
const mono = (size: number) => `${size}px ${MONO}`;

class Painter {
  y = PAD;

  constructor(
    private readonly ctx: CanvasRenderingContext2D,
    private readonly draw: boolean,
  ) {}

  private lines(text: string, font: string, width: number, firstWidth = width): string[] {
    this.ctx.font = font;
    const result: string[] = [];
    let line = "";
    let limit = firstWidth;
    for (const word of text.split(/\s+/).filter(Boolean)) {
      const candidate = line ? `${line} ${word}` : word;
      if (line && this.ctx.measureText(candidate).width > limit) {
        result.push(line);
        line = word;
        limit = width;
      } else line = candidate;
    }
    if (line) result.push(line);
    return result;
  }

  private show(lines: string[], x: number, font: string, color: string, lineHeight: number, y = this.y) {
    if (!this.draw) return;
    this.ctx.font = font;
    this.ctx.fillStyle = color;
    this.ctx.textBaseline = "top";
    lines.forEach((line, index) => this.ctx.fillText(line, x, y + index * lineHeight));
  }

  text(value: string, font: string, color: string, lineHeight: number, gap = 10, x = PAD, width = CONTENT) {
    const lines = this.lines(value, font, width);
    this.show(lines, x, font, color, lineHeight);
    this.y += lines.length * lineHeight + gap;
  }

  rule(weight: number, color: string, gap = 12) {
    if (this.draw) {
      this.ctx.strokeStyle = color;
      this.ctx.lineWidth = weight;
      this.ctx.beginPath();
      this.ctx.moveTo(PAD, this.y + weight / 2);
      this.ctx.lineTo(PAD + CONTENT, this.y + weight / 2);
      this.ctx.stroke();
    }
    this.y += weight + gap;
  }

  section(title: string) {
    this.y += 22;
    this.rule(1.5, C.ink, 14);
    this.text(title.toUpperCase(), display(24), C.ink, 26, 14);
  }

  caption({ label, text }: Caption) {
    const labelFont = display(13);
    this.ctx.font = labelFont;
    const labelWidth = this.ctx.measureText(label).width;
    const lines = this.lines(text, serif(13, true), CONTENT, CONTENT - labelWidth - 8);
    if (this.draw) {
      this.ctx.font = labelFont;
      this.ctx.fillStyle = C.ink;
      this.ctx.textBaseline = "top";
      this.ctx.fillText(label, PAD, this.y);
      // The first line sits beside the label; the rest wrap under it.
      this.show(lines.slice(0, 1), PAD + labelWidth + 8, serif(13, true), C.inkSoft, 18, this.y);
      this.show(lines.slice(1), PAD, serif(13, true), C.inkSoft, 18, this.y + 18);
    }
    this.y += Math.max(1, lines.length) * 18 + 14;
  }

  figures(items: { value: string; label: string }[]) {
    const gap = 24;
    const width = (CONTENT - gap * (items.length - 1)) / items.length;
    const start = this.y;
    let bottom = start;
    items.forEach((item, index) => {
      const x = PAD + index * (width + gap);
      const valueFont = mono(34);
      this.show([item.value], x, valueFont, C.ink, 40, start);
      const labelLines = this.lines(item.label, serif(14), width);
      this.show(labelLines, x, serif(14), C.inkSoft, 19, start + 46);
      bottom = Math.max(bottom, start + 46 + labelLines.length * 19);
    });
    this.y = bottom + 18;
  }

  chart(geometry: ChartGeometry | null, empty: string) {
    if (!geometry) {
      this.text(empty, serif(14, true), C.inkSoft, 20, 12);
      return;
    }
    const scale = CONTENT / geometry.width;
    const height = geometry.height * scale;
    const origin = this.y;
    const at = (x: number, y: number): [number, number] => [PAD + x * scale, origin + y * scale];
    const { plot } = geometry;
    const ctx = this.ctx;
    if (this.draw) {
      ctx.save();
      ctx.lineWidth = 1;
      ctx.strokeStyle = C.hairline;
      geometry.yTicks.forEach(tick => {
        const [x0, y0] = at(plot.left, tick.y);
        const [x1] = at(plot.right, tick.y);
        ctx.beginPath();
        ctx.moveTo(x0, y0);
        ctx.lineTo(x1, y0);
        ctx.stroke();
        ctx.font = mono(11);
        ctx.fillStyle = C.inkSoft;
        ctx.textAlign = "right";
        ctx.textBaseline = "middle";
        ctx.fillText(tick.label, x0 - 8, y0);
      });
      ctx.textBaseline = "top";
      geometry.xTicks.forEach(tick => {
        const [x0, y0] = at(tick.x, plot.bottom);
        ctx.font = mono(11);
        ctx.fillStyle = C.inkSoft;
        ctx.textAlign = tick.anchor === "middle" ? "center" : tick.anchor;
        ctx.fillText(tick.label, x0, y0 + 8);
      });
      ctx.textAlign = "left";
      ctx.strokeStyle = C.ink;
      ctx.lineWidth = 1;
      const [ax0, ay0] = at(plot.left, plot.top);
      const [ax1, ay1] = at(plot.left, plot.bottom);
      const [bx1, by1] = at(plot.right, plot.bottom);
      ctx.beginPath();
      ctx.moveTo(ax0, ay0);
      ctx.lineTo(ax1, ay1);
      ctx.lineTo(bx1, by1);
      ctx.stroke();
      geometry.bands.forEach(polygon => {
        ctx.beginPath();
        polygon.forEach(([x, y], index) => {
          const [px, py] = at(x, y);
          if (index === 0) ctx.moveTo(px, py);
          else ctx.lineTo(px, py);
        });
        ctx.closePath();
        ctx.fillStyle = C.paperDeep;
        ctx.fill();
        ctx.strokeStyle = "rgba(21, 19, 16, 0.45)";
        ctx.lineWidth = 0.8;
        ctx.stroke();
      });
      const strokeLine = (line: [number, number][], color: string, width: number, dash: number[]) => {
        ctx.beginPath();
        line.forEach(([x, y], index) => {
          const [px, py] = at(x, y);
          if (index === 0) ctx.moveTo(px, py);
          else ctx.lineTo(px, py);
        });
        ctx.setLineDash(dash);
        ctx.strokeStyle = color;
        ctx.lineWidth = width;
        ctx.lineJoin = "round";
        ctx.stroke();
        ctx.setLineDash([]);
      };
      geometry.baselines.forEach(line => strokeLine(line, C.ink, 1, [4, 3]));
      geometry.medians.forEach(line => strokeLine(line, C.red, 2.6, []));
      geometry.actual.forEach(([x, y]) => {
        const [px, py] = at(x, y);
        ctx.beginPath();
        ctx.arc(px, py, 3.2, 0, Math.PI * 2);
        ctx.fillStyle = C.blue;
        ctx.fill();
      });
      geometry.flagged.forEach(([x, y]) => {
        const [px, py] = at(x, y);
        ctx.beginPath();
        ctx.arc(px, py, 4.2, 0, Math.PI * 2);
        ctx.fillStyle = C.paper;
        ctx.fill();
        ctx.strokeStyle = C.blue;
        ctx.lineWidth = 1.2;
        ctx.stroke();
      });
      if (geometry.cutoffX !== null) {
        const [cx, cy0] = at(geometry.cutoffX, plot.top);
        const [, cy1] = at(geometry.cutoffX, plot.bottom);
        ctx.beginPath();
        ctx.moveTo(cx, cy0);
        ctx.lineTo(cx, cy1);
        ctx.strokeStyle = C.red;
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(cx, cy0, 3, 0, Math.PI * 2);
        ctx.fillStyle = C.red;
        ctx.fill();
        ctx.font = mono(11);
        ctx.fillStyle = C.blue;
        ctx.fillText("issued", cx + 6, cy0 + 2);
      }
    }
    this.y = origin + height + 34;
  }

  table(head: string[], rows: string[][]) {
    const weights = head.map((_, index) => (index === 0 ? 1.3 : index === head.length - 1 ? 1.8 : 1));
    const total = weights.reduce((sum, value) => sum + value, 0);
    const widths = weights.map(weight => (CONTENT * weight) / total);
    const xs = widths.map((_, index) => PAD + widths.slice(0, index).reduce((sum, value) => sum + value, 0));
    this.rule(1.5, C.ink, 8);
    const headLines = head.map((title, index) => this.lines(title.toUpperCase(), display(12), widths[index] - 8));
    const headHeight = Math.max(...headLines.map(lines => lines.length)) * 16;
    headLines.forEach((lines, index) => this.show(lines, xs[index], display(12), C.ink, 16));
    this.y += headHeight + 8;
    rows.forEach(row => {
      const cells = row.map((value, index) => {
        const font = index === 0 ? serif(14) : mono(12);
        return { lines: this.lines(value, font, widths[index] - 10), font };
      });
      const rowHeight = Math.max(...cells.map(cell => cell.lines.length)) * 19;
      if (this.draw) {
        this.ctx.strokeStyle = C.hairline;
        this.ctx.lineWidth = 1;
        this.ctx.beginPath();
        this.ctx.moveTo(PAD, this.y - 4);
        this.ctx.lineTo(PAD + CONTENT, this.y - 4);
        this.ctx.stroke();
      }
      cells.forEach((cell, index) => this.show(cell.lines, xs[index], cell.font, C.ink, 19));
      this.y += rowHeight + 10;
    });
    this.y += 8;
  }

  facts(rows: { label: string; value: string }[]) {
    const labelWidth = 170;
    rows.forEach(row => {
      const labels = this.lines(row.label.toUpperCase(), display(12), labelWidth - 10);
      const values = this.lines(row.value, serif(14), CONTENT - labelWidth);
      const rowHeight = Math.max(labels.length * 16, values.length * 20);
      if (this.draw) {
        this.ctx.strokeStyle = C.hairline;
        this.ctx.lineWidth = 1;
        this.ctx.beginPath();
        this.ctx.moveTo(PAD, this.y - 5);
        this.ctx.lineTo(PAD + CONTENT, this.y - 5);
        this.ctx.stroke();
      }
      this.show(labels, PAD, display(12), C.ink, 16);
      this.show(values, PAD + labelWidth, serif(14), C.ink, 20);
      this.y += rowHeight + 10;
    });
    this.y += 4;
  }

  block(block: Block) {
    switch (block.kind) {
      case "figures":
        this.figures(block.items);
        break;
      case "section":
        this.section(block.title);
        break;
      case "text":
        if (block.tone === "limit") {
          this.rule(1, C.ink, 14);
          this.text(block.text, serif(14, true), C.inkSoft, 20, 14);
        } else this.text(block.text, serif(14), C.ink, 20, 12);
        break;
      case "facts":
        this.facts(block.rows);
        break;
      case "table":
        this.caption(block.caption);
        this.table(block.head, block.rows);
        break;
      case "chart":
        this.caption(block.caption);
        this.chart(block.chart, block.empty);
        break;
    }
  }
}

function layout(receipt: Receipt, ctx: CanvasRenderingContext2D, draw: boolean): number {
  const painter = new Painter(ctx, draw);
  painter.y = PAD + 56;
  painter.text(receipt.verdict.toUpperCase(), display(38), C.ink, 40, 16);
  receipt.blocks.forEach(block => painter.block(block));
  painter.rule(1.5, C.ink, 14);
  painter.text(`${receipt.recordLabel}: ${receipt.recordId}`, mono(12), C.inkSoft, 18, 6);
  painter.text(`${MADE_WITH} · ${REPO_LABEL}`, mono(12), C.ink, 18, 0);
  return painter.y + PAD;
}

function drawMasthead(ctx: CanvasRenderingContext2D, mark: HTMLImageElement | null, kind: Receipt["kind"]) {
  if (mark) ctx.drawImage(mark, PAD, PAD, 32, 32);
  ctx.font = display(22);
  ctx.fillStyle = C.ink;
  ctx.textBaseline = "top";
  ctx.fillText("FORECAST ANYTHING", PAD + 42, PAD + 4);
  const label = kind === "report" ? "BACKTEST REPORT" : kind === "run" ? "FORECAST" : "QUESTION";
  ctx.font = display(13);
  ctx.textAlign = "right";
  ctx.fillStyle = C.inkSoft;
  ctx.fillText(label, PAD + CONTENT, PAD + 10);
  ctx.textAlign = "left";
  ctx.strokeStyle = C.ink;
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.moveTo(PAD, PAD + 46);
  ctx.lineTo(PAD + CONTENT, PAD + 46);
  ctx.stroke();
}

function loadMark(markup: string): Promise<HTMLImageElement | null> {
  return new Promise(resolve => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => resolve(null);
    const sized = markup.replace("<svg ", '<svg width="32" height="32" ');
    image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(sized)}`;
  });
}

export async function renderReceiptPng(receipt: Receipt, markup: string): Promise<Blob> {
  const mark = await loadMark(markup);
  const measureCanvas = document.createElement("canvas");
  const measureContext = measureCanvas.getContext("2d");
  if (!measureContext) throw new Error("canvas unavailable");
  const height = layout(receipt, measureContext, false);

  const canvas = document.createElement("canvas");
  canvas.width = WIDTH * SCALE;
  canvas.height = Math.ceil(height) * SCALE;
  const ctx = canvas.getContext("2d");
  if (!ctx) throw new Error("canvas unavailable");
  ctx.scale(SCALE, SCALE);
  ctx.fillStyle = C.paper;
  ctx.fillRect(0, 0, WIDTH, height);
  drawMasthead(ctx, mark, receipt.kind);
  layout(receipt, ctx, true);
  return await new Promise<Blob>((resolve, reject) =>
    canvas.toBlob(blob => (blob ? resolve(blob) : reject(new Error("png encoding failed"))), "image/png"),
  );
}
