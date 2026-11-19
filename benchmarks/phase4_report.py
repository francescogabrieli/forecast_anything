"""Phase 4 report: automatic selection compared with the best validation Timestral member.

Primary domains (objective O1) are declared here, not in the frozen manifest, so the
frozen split and replay identity stay unchanged. Acceptance criteria apply to the
primary domains only (rule changed in Phase 5, 2026-11-19). GIFT-Eval domains are
exploratory and appear as information only.
"""

from __future__ import annotations

from .phase1b_scoring import holm_adjust

PRIMARY_DOMAINS = ("retail", "energy", "macro", "web_traffic")
TIMESTRAL_MEMBERS = ("timestral_28m", "timestral_123m")
CANDIDATE_REFERENCES = ("ensemble_timestral_pair", "timestral_28m", "timestral_123m")
MASE_RATIO_LIMIT = 1.01
CRPS_RATIO_LIMIT = 1.05


def _ratio(value, reference):
    if value is None or reference is None or reference <= 0:
        return None
    return value / reference


def _metric(summary, domain, horizon, provider, key):
    return summary.get((domain, horizon, provider), {}).get(key)


def _best_single(summary, domain, horizon):
    """Best Timestral member on validation MASE; ties go to the simpler 28M."""
    available = {
        name: _metric(summary, domain, horizon, name, "mase")
        for name in TIMESTRAL_MEMBERS
    }
    available = {name: value for name, value in available.items() if value is not None}
    if not available:
        return None
    return min(
        available, key=lambda name: (available[name], TIMESTRAL_MEMBERS.index(name))
    )


def _comparison(comparisons, domain, horizon, comparator):
    return next(
        (
            row
            for row in comparisons
            if row["domain"] == domain
            and row["horizon"] == horizon
            and row["provider"] == "pipeline_auto"
            and row["comparator"] == comparator
        ),
        None,
    )


def _group_entry(domain, horizon, summary, comparisons, decision):
    best = _best_single(summary, domain, horizon)
    auto_mase = _metric(summary, domain, horizon, "pipeline_auto", "mase")
    auto_crps = _metric(summary, domain, horizon, "pipeline_auto", "crps")
    entry = {
        "domain": domain,
        "horizon": horizon,
        "status": "principal" if domain in PRIMARY_DOMAINS else "esplorativo",
        "selected_candidate": decision.get("selected"),
        "selected_variant": decision.get("variant"),
        "calibrated": decision.get("calibrated"),
        "best_single_timestral": best,
        "mase": {
            name: _metric(summary, domain, horizon, name, "mase")
            for name in (*CANDIDATE_REFERENCES, "pipeline_auto")
        },
        "crps": {
            name: _metric(summary, domain, horizon, name, "crps")
            for name in (*CANDIDATE_REFERENCES, "pipeline_auto")
        },
        "mase_ratio_vs_best_single": _ratio(
            auto_mase, _metric(summary, domain, horizon, best, "mase") if best else None
        ),
        "crps_ratio_vs_best_single": _ratio(
            auto_crps, _metric(summary, domain, horizon, best, "crps") if best else None
        ),
        "mase_ratio_vs_timestral_28m": _ratio(
            auto_mase, _metric(summary, domain, horizon, "timestral_28m", "mase")
        ),
        "crps_ratio_vs_timestral_28m": _ratio(
            auto_crps, _metric(summary, domain, horizon, "timestral_28m", "crps")
        ),
        "bootstrap_lower_vs_best_single": None,
        "diebold_mariano_p_vs_best_single": None,
    }
    row = _comparison(comparisons, domain, horizon, best) if best else None
    if row is not None:
        entry["bootstrap_lower_vs_best_single"] = row["bootstrap"].get("lower")
        entry["bootstrap_relative_skill_lower_vs_best_single"] = row["bootstrap"].get(
            "relative_skill_lower"
        )
        entry["diebold_mariano_p_vs_best_single"] = row["diebold_mariano"].get(
            "p_value"
        )
    return entry


def phase4_report(origin_scores, summary, comparisons, auto_selection, artifacts):
    """Build the Phase 4 summary; holdout rows are counted and must stay zero."""
    holdout_score_rows = sum(1 for row in origin_scores if row["split"] == "final")
    holdout_forecasts = sum(1 for row in artifacts if row["split"] == "final")
    groups = sorted({(row["domain"], row["horizon"]) for row in origin_scores})
    entries = [
        _group_entry(
            domain,
            horizon,
            summary,
            comparisons,
            auto_selection.get(f"{domain}:{horizon}", {}),
        )
        for domain, horizon in groups
    ]
    primary = [entry for entry in entries if entry["status"] == "principal"]
    p_values = [entry["diebold_mariano_p_vs_best_single"] for entry in primary]
    primary_holm = (
        holm_adjust(p_values)
        if p_values and all(value is not None for value in p_values)
        else None
    )
    for entry, adjusted in zip(
        primary, primary_holm or [None] * len(primary), strict=True
    ):
        entry["holm_adjusted_p_vs_best_single"] = adjusted
    mase_ratios = {
        f"{entry['domain']}:{entry['horizon']}": entry["mase_ratio_vs_best_single"]
        for entry in primary
    }
    crps_ratios = {
        f"{entry['domain']}:{entry['horizon']}": entry["crps_ratio_vs_best_single"]
        for entry in primary
        if entry["crps_ratio_vs_best_single"] is not None
    }
    acceptance = {
        "pipeline_auto_mase_not_worse_than_best_single_by_more_than_1pct": {
            "passed": len(mase_ratios) == len(primary)
            and all(
                value is not None and value <= MASE_RATIO_LIMIT
                for value in mase_ratios.values()
            ),
            "groups": mase_ratios,
        },
        "pipeline_auto_crps_not_worse_than_best_single_by_more_than_5pct": {
            "passed": bool(crps_ratios)
            and all(value <= CRPS_RATIO_LIMIT for value in crps_ratios.values()),
            "groups": crps_ratios,
        },
        "holdout_forecasts_and_score_rows_are_zero": {
            "passed": holdout_forecasts == 0 and holdout_score_rows == 0,
            "holdout_forecasts": holdout_forecasts,
            "holdout_score_rows": holdout_score_rows,
        },
    }
    return {
        "schema_version": 1,
        "primary_domains": list(PRIMARY_DOMAINS),
        "primary_holm_family": "four primary domains, Holm over their DM p-values",
        "holdout_forecasts": holdout_forecasts,
        "holdout_score_rows": holdout_score_rows,
        "groups": entries,
        "acceptance": acceptance,
    }
