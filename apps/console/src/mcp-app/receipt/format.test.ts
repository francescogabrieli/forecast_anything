import { describe, expect, it } from "vitest";
import { formatCount, formatDateTime, formatPercent, formatRatio, formatShortDate, shortId } from "./format";

describe("formatCount", () => {
  it("keeps three significant figures with a magnitude suffix", () => {
    expect(formatCount(1123400)).toBe("1.12M");
    expect(formatCount(957116.1987973761)).toBe("957K");
    expect(formatCount(12345)).toBe("12.3K");
    expect(formatCount(1.5e9)).toBe("1.5B");
    expect(formatCount(-2500000)).toBe("-2.5M");
  });

  it("keeps small values readable without a suffix", () => {
    expect(formatCount(0.85)).toBe("0.85");
    expect(formatCount(12.345)).toBe("12.3");
    expect(formatCount(0)).toBe("0");
  });

  it("shows a dash for missing or non-finite values", () => {
    expect(formatCount(null)).toBe("—");
    expect(formatCount(undefined)).toBe("—");
    expect(formatCount(Number.NaN)).toBe("—");
    expect(formatCount(Number.POSITIVE_INFINITY)).toBe("—");
  });
});

describe("formatRatio and formatPercent", () => {
  it("rounds ratios to two decimals and shares to whole percent", () => {
    expect(formatRatio(0.7068)).toBe("0.71");
    expect(formatRatio(1)).toBe("1.00");
    expect(formatPercent(9 / 11)).toBe("82%");
    expect(formatPercent(0.78)).toBe("78%");
  });

  it("shows a dash when there is no value", () => {
    expect(formatRatio(null)).toBe("—");
    expect(formatPercent(undefined)).toBe("—");
  });
});

describe("dates and identifiers", () => {
  it("formats UTC times in English regardless of the host locale", () => {
    expect(formatDateTime("2026-12-07T09:30:00Z")).toMatch(/Dec 7, 2026.*09:30 UTC/);
    expect(formatShortDate(Date.parse("2026-10-24T00:00:00Z"))).toBe("Oct 24");
  });

  it("shortens long identifiers and keeps short ones whole", () => {
    expect(shortId("report-7f3a9c21e04b8d52a61c")).toBe("report-7…a61c");
    expect(shortId("run-1")).toBe("run-1");
  });
});
