"""Phase 6 report: stable-block selection, reliability labels and criterion V1.

All metrics are validation (selection) metrics. The reference for criterion V1 is
the better of the two Timestral single members on validation MASE, the same
convention the Phase 5 covariate reference uses. Holdout rows are counted and must
be zero. The rule itself was fixed before this report was produced; see
benchmarks/pipeline.md, section Fase 6.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict

from .phase1b_scoring import holm_adjust, panel_bootstrap, panel_diebold_mariano

RULE_FIXED_AT = "2026-11-20T21:56:28+01:00"
RULE_NAME = "significance_consistent_blocks_then_crps"
MEMBERS = ("timestral_28m", "timestral_123m")
PRIMARY_DOMAINS = ("retail", "energy", "macro", "web_traffic")
MASE_LIMIT = 1.01
CRPS_LIMIT = 1.05


def _metric(summary, domain, horizon, provider, key):
    return summary.get((domain, horizon, provider), {}).get(key)


def best_single(summary, domain, horizon):
    """Timestral member with the lowest validation MASE; ties keep the listed order."""
    scored = [
        (value, index, name)
        for index, name in enumerate(MEMBERS)
        if (value := _metric(summary, domain, horizon, name, "mase")) is not None
    ]
    return min(scored)[2] if scored else None


def _ratio(value, reference):
    if value is None or not reference:
        return None
    return value / reference


def _domain_row(summary, domain, horizon):
    single = best_single(summary, domain, horizon)
    auto_mase = _metric(summary, domain, horizon, "pipeline_auto", "mase")
    auto_crps = _metric(summary, domain, horizon, "pipeline_auto", "crps")
    single_mase = _metric(summary, domain, horizon, single, "mase") if single else None
    single_crps = _metric(summary, domain, horizon, single, "crps") if single else None
    mase_ratio = _ratio(auto_mase, single_mase)
    crps_ratio = _ratio(auto_crps, single_crps)
    passed = (
        mase_ratio is not None
        and crps_ratio is not None
        and mase_ratio <= MASE_LIMIT
        and crps_ratio <= CRPS_LIMIT
    )
    return {
        "domain": domain,
        "horizon": horizon,
        "reference_member": single,
        "pipeline_auto_mase": auto_mase,
        "reference_mase": single_mase,
        "mase_ratio": mase_ratio,
        "pipeline_auto_crps": auto_crps,
        "reference_crps": single_crps,
        "crps_ratio": crps_ratio,
        "passed": passed,
    }


def criterion_v1(summary) -> dict:
    """Criterion V1: MASE ratio <= 1.01 and CRPS ratio <= 1.05 on every primary domain."""
    rows = []
    for domain in PRIMARY_DOMAINS:
        horizons = sorted(
            {h for (d, h, p) in summary if d == domain and p == "pipeline_auto"}
        )
        rows.extend(_domain_row(summary, domain, horizon) for horizon in horizons)
    covered = {row["domain"] for row in rows}
    return {
        "passed": covered == set(PRIMARY_DOMAINS)
        and all(row["passed"] for row in rows),
        "domains": rows,
        "domains_passed": sorted({row["domain"] for row in rows if row["passed"]}),
        "limits": {"mase_ratio_at_most": MASE_LIMIT, "crps_ratio_at_most": CRPS_LIMIT},
        "reference": "better Timestral single member by validation MASE",
    }


def _seed(*parts) -> int:
    text = ":".join(map(str, ("phase6", *parts))).encode()
    return int.from_bytes(hashlib.sha256(text).digest()[:4], "big")


def comparisons(origin_scores, summary) -> list[dict]:
    """Paired block bootstrap and Holm-adjusted Diebold-Mariano against the best single."""
    grouped = defaultdict(list)
    for row in origin_scores:
        grouped[(row["domain"], row["horizon"])].append(row)
    entries = []
    for domain in PRIMARY_DOMAINS:
        for (group_domain, horizon), group in sorted(grouped.items()):
            single = best_single(summary, group_domain, horizon)
            if group_domain != domain or single is None:
                continue
            selection = [row for row in group if row["split"] == "selection"]
            if not selection:
                continue
            stride = min(row["stride"] for row in selection)
            bootstrap = panel_bootstrap(
                group,
                "pipeline_auto",
                single,
                "mase",
                horizon=horizon,
                stride=stride,
                seed=_seed(domain, horizon, single),
            )
            dm = panel_diebold_mariano(
                group, "pipeline_auto", single, "mase", horizon=horizon, stride=stride
            )
            entries.append(
                {
                    "domain": domain,
                    "horizon": horizon,
                    "reference_member": single,
                    "bootstrap_lower": bootstrap.get("lower"),
                    "bootstrap_relative_lower": bootstrap.get("relative_skill_lower"),
                    "diebold_mariano_p": dm.get("p_value"),
                    "holm_adjusted_p": None,
                }
            )
    adjusted = holm_adjust([entry["diebold_mariano_p"] for entry in entries])
    for entry, value in zip(entries, adjusted, strict=True):
        entry["holm_adjusted_p"] = value
    return entries


def _selection_entry(value) -> dict:
    return {
        "selected": value.get("selected"),
        "level": value.get("level"),
        "reason": value.get("reason"),
        "development_origins": value.get("development_origins"),
        "reliability": value.get("reliability"),
        "reliability_reason": value.get("reliability_reason"),
        "blocks_won": value.get("blocks_won"),
        "runner_up": value.get("runner_up"),
        "margin_lower": value.get("margin_lower"),
        "challenges": value.get("challenges"),
    }


def phase6_report(origin_scores, summary, auto_selection, artifacts) -> dict:
    """Phase 6 summary: criterion V1, comparisons, reliability labels, holdout counts."""
    holdout_score_rows = sum(1 for row in origin_scores if row["split"] == "final")
    holdout_forecasts = sum(1 for row in artifacts if row["split"] == "final")
    criterion = criterion_v1(summary)
    criterion["passed"] = (
        criterion["passed"] and holdout_forecasts == 0 and holdout_score_rows == 0
    )
    return {
        "schema_version": 1,
        "rule": RULE_NAME,
        "rule_fixed_at": RULE_FIXED_AT,
        "holdout_forecasts": holdout_forecasts,
        "holdout_score_rows": holdout_score_rows,
        "criterion_v1": criterion,
        "comparisons": comparisons(origin_scores, summary),
        "selection": {
            key: _selection_entry(value)
            for key, value in sorted(auto_selection.items())
        },
    }
