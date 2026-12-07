// Human-readable numbers and dates for the receipt. Full precision stays in the
// structured data; the screen shows three significant figures and UTC times.

const DATE = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", year: "numeric", month: "short", day: "numeric" });
const DATE_TIME = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
const SHORT_DATE = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "short", day: "numeric" });

const MISSING = "—";

function isNumber(value: unknown): value is number {
  return typeof value === "number" && Number.isFinite(value);
}

// 1.12M, 957K, 12.3, 0.85: three significant figures with a magnitude suffix.
export function formatCount(value: number | null | undefined): string {
  if (!isNumber(value)) return MISSING;
  const magnitude = Math.abs(value);
  const [scale, suffix] = magnitude >= 1e9 ? [1e9, "B"] : magnitude >= 1e6 ? [1e6, "M"] : magnitude >= 1e3 ? [1e3, "K"] : [1, ""];
  const sign = value < 0 ? "-" : "";
  return `${sign}${String(Number((magnitude / scale).toPrecision(3)))}${suffix}`;
}

// Ratios such as relative MAE, two decimals: 0.85.
export function formatRatio(value: number | null | undefined): string {
  return isNumber(value) ? value.toFixed(2) : MISSING;
}

// Shares such as interval coverage: 78%.
export function formatPercent(share: number | null | undefined): string {
  return isNumber(share) ? `${Math.round(share * 100)}%` : MISSING;
}

export function formatDate(value: string | number): string {
  return DATE.format(new Date(value));
}

export function formatDateTime(value: string): string {
  return `${DATE_TIME.format(new Date(value))} UTC`;
}

export function formatShortDate(value: number): string {
  return SHORT_DATE.format(new Date(value));
}

// The first and last eight-ish characters, so a long ID fits on a line. The full
// ID stays available through the copy action.
export function shortId(id: string): string {
  return id.length <= 18 ? id : `${id.slice(0, 8)}…${id.slice(-4)}`;
}
