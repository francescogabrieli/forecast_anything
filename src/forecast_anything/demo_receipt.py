"""Text and HTML renderings of one demo backtest: two shapes of the same receipt.

Pure functions over the core's presentation. The terminal text and the shareable
HTML both read the same summary, so they cannot disagree, and nothing here
recomputes a score.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

from .contracts import BacktestForecastOrigin, PartitionIntervalCoverage
from .presentations.backtest import BacktestPresentation, BacktestSummary

STATIC_SCHEMA = "forecast-anything-static-receipt-v1"
# The built receipt view (apps/console, MCP app build) that the HTML file embeds.
VIEW_PATH = Path(__file__).resolve().parent / "mcp_adapter" / "ui_dist" / "context.html"
EMBED_ID = "fa-static-receipt"
_REASONS = {
    "no_interval_quantiles": "no 10-90% band",
    "no_evaluated_origins": "no evaluated origins",
}


def baseline_label(period: int) -> str:
    """Name the seasonal comparator for daily data, as the receipt view does."""
    if period == 1:
        return "previous-period baseline"
    if period == 7:
        return "weekly seasonal baseline"
    return f"seasonal baseline with period {period}"


def verdict(summary: BacktestSummary) -> str:
    """The headline answer on the final partition, worded as the view words it."""
    if summary.status == "insufficient_evidence":
        return "Not enough evidence to compare yet"
    baseline = baseline_label(summary.selection.baseline_period)
    if summary.final_comparison == "model_lower_mae":
        return f"Lower error than the {baseline}"
    if summary.final_comparison == "model_higher_mae":
        return f"Higher error than the {baseline}"
    if summary.final_comparison == "equal_mae":
        return f"Same error as the {baseline}"
    return "No comparison is available"


def _ratio(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}"


def _band(item: PartitionIntervalCoverage) -> str:
    if item.interval_coverage is None or item.interval_cells == 0:
        reason = _REASONS.get(item.interval_coverage_reason or "", "not evaluable")
        return f"n/a ({reason})"
    return (
        f"{item.interval_coverage:.1%} ({item.covered_cells} of {item.interval_cells})"
    )


def _table(summary: BacktestSummary) -> list[str]:
    coverage = {item.partition: item for item in summary.partition_interval_coverage}
    not_scored = [
        score.excluded + score.failed + score.insufficient
        for score in summary.partitions
    ]
    rows: list[tuple[str, str, str, str, str, str]] = [
        (
            score.partition,
            str(score.planned),
            str(score.evaluated),
            str(unscored),
            _ratio(score.relative_mae),
            _band(coverage[score.partition]),
        )
        for score, unscored in zip(summary.partitions, not_scored, strict=True)
    ]
    cells = sum(item.interval_cells for item in coverage.values())
    covered = sum(item.covered_cells for item in coverage.values())
    overall = f"{covered / cells:.1%} ({covered} of {cells})" if cells else "n/a"
    rows.append(
        (
            "overall",
            str(sum(score.planned for score in summary.partitions)),
            str(sum(score.evaluated for score in summary.partitions)),
            str(sum(not_scored)),
            "-",
            overall,
        )
    )
    head = (
        "Partition",
        "Planned",
        "Evaluated",
        "Not scored",
        "Relative MAE",
        "10-90% band",
    )
    widths = [max(len(head[i]), *(len(row[i]) for row in rows)) for i in range(6)]
    lines = ["  ".join(text.ljust(widths[i]) for i, text in enumerate(head)).rstrip()]
    lines += [
        "  ".join(text.ljust(widths[i]) for i, text in enumerate(row)).rstrip()
        for row in rows
    ]
    return lines


def terminal_receipt(
    title: str,
    presentation: BacktestPresentation,
    *,
    data_line: str,
    receipt_path: str | None,
    color: bool = False,
) -> str:
    """A compact ASCII receipt; bold only when the caller says stdout is a terminal."""
    summary = presentation.summary
    final = next(item for item in summary.partitions if item.partition == "final")
    headline = verdict(summary)
    if color:
        headline = f"\033[1m{headline}\033[0m"
    lines = [
        title,
        "=" * len(title),
        "",
        f"Verdict   {headline}",
        f"          Final partition, relative MAE {_ratio(final.relative_mae)} "
        "(model error / baseline error; below 1 favours the model)",
        "Model     Timestral 28M, pinned checkpoint, CPU",
        f"Baseline  seasonal naive, period {summary.selection.baseline_period} "
        f"({baseline_label(summary.selection.baseline_period)})",
        f"Data      {data_line}",
        "",
        *_table(summary),
        "",
        "Coverage is the share of scored periods whose actual fell inside the model's",
        "10-90% band; the nominal share is 80%.",
        summary.interpretation_limit,
    ]
    if receipt_path is not None:
        lines += ["", f"Receipt file: {receipt_path}"]
    return "\n".join(lines) + "\n"


def static_payload(
    presentation: BacktestPresentation, final_origins: Sequence[BacktestForecastOrigin]
) -> dict:
    """The JSON the receipt view reads in static mode: presentation plus final pages."""
    return {
        "schema_version": STATIC_SCHEMA,
        "kind": "report",
        "presentation": presentation.model_dump(mode="json"),
        "final_origins": [origin.model_dump(mode="json") for origin in final_origins],
    }


def receipt_document(view_html: str, payload: dict) -> str:
    """Embed the payload in the built view as inert JSON, so it stays one file."""
    data = json.dumps(
        payload, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    )
    # JSON never needs these characters raw here; escaping them keeps "</script>" out.
    safe = data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    tag = f'<script type="application/json" id="{EMBED_ID}">{safe}</script>'
    index = view_html.rfind("</body>")
    if index == -1:
        raise ValueError("the receipt view has no body element")
    return view_html[:index] + tag + view_html[index:]
