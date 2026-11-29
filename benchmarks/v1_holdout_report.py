"""Score the V1 holdout forecasts and apply the pre-registered criterion.

Pure functions over forecast artifacts, so the criterion and the report can be
tested on synthetic data without touching the real holdout.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict

from .phase1b_pipeline import _metric_rows
from .phase1b_scoring import (
    holm_adjust,
    panel_bootstrap,
    panel_diebold_mariano,
    summarize,
)

PRIMARY = {
    "m5_hierarchy": "retail",
    "energy_reactive": "energy",
    "m4_daily": "macro",
    "wikipedia": "web_traffic",
}
# Fixed in Phase 6 on exploration origins only (pipeline-auto-dev-selection-v4).
DECISIONS = {domain: "timestral_123m" for domain in PRIMARY.values()}
SINGLES = ("timestral_28m", "timestral_123m")
COMPARATORS = ("seasonal_naive", "ets", "theta", "autoarima")
MASE_LIMIT = 1.01
CRPS_LIMIT = 1.05


def _ratio(value, reference):
    if value is None or reference is None or reference <= 0:
        return None
    return value / reference


def _seed(*parts) -> int:
    text = ":".join(str(part) for part in parts)
    return int.from_bytes(hashlib.sha256(text.encode()).digest()[:4], "big")


def _primary(summary, domain, horizon):
    def metric(provider, key):
        return summary.get((domain, horizon, provider), {}).get(key)

    candidates = {name: metric(name, "mase") for name in SINGLES}
    available = {name: value for name, value in candidates.items() if value is not None}
    reference = (
        min(available, key=lambda name: (available[name], SINGLES.index(name)))
        if available
        else None
    )
    automatic = DECISIONS[domain]
    mase_ratio = _ratio(metric(automatic, "mase"), metric(reference, "mase"))
    crps_ratio = _ratio(metric(automatic, "crps"), metric(reference, "crps"))
    passed = (
        mase_ratio is not None
        and crps_ratio is not None
        and mase_ratio <= MASE_LIMIT
        and crps_ratio <= CRPS_LIMIT
    )
    return {
        "domain": domain,
        "horizon": horizon,
        "automatic": automatic,
        "reference": reference,
        "automatic_mase": metric(automatic, "mase"),
        "reference_mase": metric(reference, "mase"),
        "automatic_crps": metric(automatic, "crps"),
        "reference_crps": metric(reference, "crps"),
        "mase_ratio": mase_ratio,
        "crps_ratio": crps_ratio,
        "passed": passed,
    }


def _secondary(rows, summary):
    grouped = defaultdict(list)
    for row in rows:
        grouped[(row["domain"], row["horizon"])].append(row)
    result = []
    for (domain, horizon), panel in sorted(grouped.items()):
        stride = min(row["stride"] for row in panel)
        entries = []
        for comparator in COMPARATORS:
            model = summary.get((domain, horizon, "timestral_123m"), {}).get("mase")
            reference = summary.get((domain, horizon, comparator), {}).get("mase")
            entries.append(
                {
                    "domain": domain,
                    "horizon": horizon,
                    "provider": "timestral_123m",
                    "comparator": comparator,
                    "relative_mase": _ratio(model, reference),
                    "bootstrap": panel_bootstrap(
                        panel,
                        "timestral_123m",
                        comparator,
                        "mase",
                        horizon=horizon,
                        stride=stride,
                        seed=_seed(domain, horizon, "timestral_123m", comparator),
                        split="final",
                    ),
                    "diebold_mariano": panel_diebold_mariano(
                        panel,
                        "timestral_123m",
                        comparator,
                        "mase",
                        horizon=horizon,
                        stride=stride,
                        split="final",
                    ),
                }
            )
        adjusted = holm_adjust(
            [entry["diebold_mariano"].get("p_value") for entry in entries]
        )
        for entry, value in zip(entries, adjusted, strict=True):
            entry["holm_adjusted_p"] = value
        result.extend(entries)
    return result


def evaluate(artifacts) -> dict:
    """Apply the protocol to final-partition artifacts of the primary datasets."""
    if any(row["split"] != "final" for row in artifacts):
        raise ValueError("V1 evaluation accepts final-partition artifacts only")
    if any(row["dataset"] not in PRIMARY for row in artifacts):
        raise ValueError("V1 evaluation covers the four primary datasets only")
    rows = _metric_rows(artifacts, allow_final=True)
    summary = summarize(rows, split="final")
    groups = sorted({(row["domain"], row["horizon"]) for row in rows})
    if {domain for domain, _ in groups} != set(PRIMARY.values()):
        raise ValueError("V1 evaluation needs every primary domain")
    primary = [_primary(summary, domain, horizon) for domain, horizon in groups]
    return {
        "schema_version": 1,
        "criterion": {"mase_limit": MASE_LIMIT, "crps_limit": CRPS_LIMIT},
        "primary": primary,
        "passed": all(item["passed"] for item in primary),
        "summary": [
            {"domain": domain, "horizon": horizon, "provider": provider, **values}
            for (domain, horizon, provider), values in sorted(summary.items())
        ],
        "secondary": _secondary(rows, summary),
        "score_rows": len(rows),
    }


def _number(value, digits=4):
    return "n/a" if value is None else f"{value:.{digits}f}"


def render_markdown(report: dict, identity: dict) -> str:
    verdict = "**passed**" if report["passed"] else "**not passed**"
    lines = [
        "# V1 holdout results",
        "",
        "Single evaluation of the final holdout under "
        "[the pre-registered protocol](v1-holdout-protocol.md) "
        f"(SHA-256 `{identity['protocol_sha256']}`). Commit `{identity['git_head']}`.",
        "",
        f"Primary criterion (MASE ratio ≤ {MASE_LIMIT}, CRPS ratio ≤ {CRPS_LIMIT} "
        f"in every domain): {verdict}.",
        "",
        "| Domain | Horizon | Automatic | Reference | MASE ratio | CRPS ratio | Result |",
        "| --- | ---: | --- | --- | ---: | ---: | --- |",
    ]
    for item in report["primary"]:
        lines.append(
            f"| {item['domain']} | {item['horizon']} | `{item['automatic']}` "
            f"| `{item['reference']}` | {_number(item['mase_ratio'])} "
            f"| {_number(item['crps_ratio'])} | {'pass' if item['passed'] else 'fail'} |"
        )
    lines += [
        "",
        "## Descriptive results",
        "",
        "Not used for any decision. MASE and CRPS are averaged per series, then "
        "per domain.",
        "",
        "| Domain | Provider | MASE | CRPS | Coverage 80% | Series | Origins |",
        "| --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for item in report["summary"]:
        lines.append(
            f"| {item['domain']} | `{item['provider']}` | {_number(item.get('mase'))} "
            f"| {_number(item.get('crps'))} | {_number(item.get('coverage_0.8'), 3)} "
            f"| {item['series_count']} | {item['origin_count']} |"
        )
    lines += [
        "",
        "Timestral 123M against each comparator: relative MASE, paired bootstrap "
        "95% interval of the relative improvement, and Holm-adjusted "
        "Diebold-Mariano p-value.",
        "",
        "| Domain | Comparator | Relative MASE | 95% interval | Holm p |",
        "| --- | --- | ---: | --- | ---: |",
    ]
    for item in report["secondary"]:
        boot = item["bootstrap"] or {}
        interval = (
            f"{_number(boot.get('lower'))} to {_number(boot.get('upper'))}"
            if boot.get("lower") is not None
            else "n/a"
        )
        lines.append(
            f"| {item['domain']} | `{item['comparator']}` "
            f"| {_number(item['relative_mase'])} | {interval} "
            f"| {_number(item.get('holm_adjusted_p'), 3)} |"
        )
    lines += [
        "",
        "These numbers describe these frozen origins only. They do not establish "
        "accuracy on other data.",
        "",
    ]
    return "\n".join(lines)
