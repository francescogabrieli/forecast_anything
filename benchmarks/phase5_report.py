"""Phase 5 report: covariate ablation, covariate comparisons and the Fase 5a criterion.

All metrics are validation (selection) metrics. Holdout rows are counted and must be
zero. The nocov reference for a domain is the better of 28M and 123M without
covariates, chosen on validation MASE. On M5 nocov is the phase 5 run; elsewhere the
plain timestral_28m/123m forecasts are already nocov.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict

from .phase1b_scoring import holm_adjust, panel_bootstrap, panel_diebold_mariano

MEMBERS = ("timestral_28m", "timestral_123m")
PRIMARY_DOMAINS = ("retail", "energy", "macro", "web_traffic")
COVARIATE_DOMAINS = ("retail", "energy", "web_traffic")
METRICS = ("mase", "smape", "crps", "coverage_0.5", "coverage_0.8", "coverage_0.9")
FASE5A_DOMAIN_MINIMUM = 2
FASE5A_DM_ALPHA = 0.05


def nocov_name(domain: str, member: str) -> str:
    return f"{member}_nocov" if domain == "retail" else member


def cov_v2_name(member: str) -> str:
    return f"{member}_cov_v2"


def _metric(summary, domain, horizon, provider, key):
    return summary.get((domain, horizon, provider), {}).get(key)


def _best(summary, domain, horizon, names):
    """Lowest validation MASE among available names; ties keep the listed order."""
    scored = [
        (value, index, name)
        for index, name in enumerate(names)
        if (value := _metric(summary, domain, horizon, name, "mase")) is not None
    ]
    return min(scored)[2] if scored else None


def _metrics_of(summary, domain, horizon, provider):
    if provider is None:
        return None
    return {key: _metric(summary, domain, horizon, provider, key) for key in METRICS}


def ablation_table(summary) -> list[dict]:
    """Validation metrics for nocov, cov_v1 (retail only) and cov_v2 per member."""
    rows = []
    for domain in COVARIATE_DOMAINS:
        horizons = sorted({horizon for (name, horizon, _) in summary if name == domain})
        for horizon in horizons:
            for member in MEMBERS:
                variants = {"nocov": nocov_name(domain, member)}
                if domain == "retail":
                    variants["cov_v1"] = member
                variants["cov_v2"] = cov_v2_name(member)
                for variant, provider in variants.items():
                    metrics = _metrics_of(summary, domain, horizon, provider)
                    if metrics is None or metrics["mase"] is None:
                        continue
                    rows.append(
                        {
                            "domain": domain,
                            "horizon": horizon,
                            "member": member,
                            "variant": variant,
                            "provider": provider,
                            **metrics,
                        }
                    )
    return rows


def _seed(*parts) -> int:
    text = ":".join(map(str, parts)).encode()
    return int.from_bytes(hashlib.sha256(text).digest()[:4], "big")


def _compare(group_rows, summary, domain, horizon, model, baseline, label):
    selection = [row for row in group_rows if row["split"] == "selection"]
    if not selection or model is None or baseline is None:
        return None
    stride = min(row["stride"] for row in selection)
    bootstrap = panel_bootstrap(
        group_rows,
        model,
        baseline,
        "mase",
        horizon=horizon,
        stride=stride,
        seed=_seed("phase5", domain, horizon, model, baseline),
    )
    dm = panel_diebold_mariano(
        group_rows, model, baseline, "mase", horizon=horizon, stride=stride
    )
    model_mase = _metric(summary, domain, horizon, model, "mase")
    baseline_mase = _metric(summary, domain, horizon, baseline, "mase")
    return {
        "comparison": label,
        "domain": domain,
        "horizon": horizon,
        "model": model,
        "baseline": baseline,
        "model_mase": model_mase,
        "baseline_mase": baseline_mase,
        "mase_ratio": None
        if model_mase is None or not baseline_mase
        else model_mase / baseline_mase,
        "bootstrap_lower": bootstrap.get("lower"),
        "bootstrap_relative_lower": bootstrap.get("relative_skill_lower"),
        "diebold_mariano_p": dm.get("p_value"),
        "holm_adjusted_p": None,
    }


def _adjust_family(entries):
    indexed = [index for index, entry in enumerate(entries) if entry is not None]
    if not indexed:
        return
    values = holm_adjust([entries[index]["diebold_mariano_p"] for index in indexed])
    for index, adjusted in zip(indexed, values, strict=True):
        entries[index]["holm_adjusted_p"] = adjusted


def comparisons(origin_scores, summary) -> list[dict]:
    """Covariate and pipeline comparisons with paired block bootstrap and DM/Holm."""
    grouped = defaultdict(list)
    for row in origin_scores:
        grouped[(row["domain"], row["horizon"])].append(row)
    covariate_family, primary_family = [], []
    for domain, horizon in sorted(grouped):
        group = grouped[(domain, horizon)]
        nocov = _best(
            summary, domain, horizon, [nocov_name(domain, m) for m in MEMBERS]
        )
        cov_v2 = None
        if domain in COVARIATE_DOMAINS:
            cov_v2 = _best(summary, domain, horizon, [cov_v2_name(m) for m in MEMBERS])
            covariate_family.append(
                _compare(
                    group, summary, domain, horizon, cov_v2, nocov, "cov_v2_vs_nocov"
                )
            )
        if domain == "retail":
            cov_v1 = _best(summary, domain, horizon, list(MEMBERS))
            covariate_family.append(
                _compare(
                    group, summary, domain, horizon, cov_v1, nocov, "cov_v1_vs_nocov"
                )
            )
            covariate_family.append(
                _compare(
                    group,
                    summary,
                    domain,
                    horizon,
                    cov_v2,
                    cov_v1,
                    "cov_v2_vs_cov_v1",
                )
            )
        if domain in PRIMARY_DOMAINS:
            primary_family.append(
                _compare(
                    group,
                    summary,
                    domain,
                    horizon,
                    "pipeline_auto",
                    nocov,
                    "pipeline_auto_vs_nocov",
                )
            )
    _adjust_family(covariate_family)
    _adjust_family(primary_family)
    return [
        entry for entry in (*covariate_family, *primary_family) if entry is not None
    ]


def phase5_report(origin_scores, summary, auto_selection, artifacts) -> dict:
    """Phase 5 summary: ablation, comparisons, Fase 5a acceptance, holdout counts."""
    holdout_score_rows = sum(1 for row in origin_scores if row["split"] == "final")
    holdout_forecasts = sum(1 for row in artifacts if row["split"] == "final")
    entries = comparisons(origin_scores, summary)
    primary = [
        entry for entry in entries if entry["comparison"] == "pipeline_auto_vs_nocov"
    ]
    passing = sorted(
        {
            entry["domain"]
            for entry in primary
            if entry["bootstrap_lower"] is not None
            and entry["bootstrap_lower"] > 0
            and entry["holm_adjusted_p"] is not None
            and entry["holm_adjusted_p"] < FASE5A_DM_ALPHA
        }
    )
    return {
        "schema_version": 1,
        "holdout_forecasts": holdout_forecasts,
        "holdout_score_rows": holdout_score_rows,
        "ablation": ablation_table(summary),
        "comparisons": entries,
        "selection": {
            key: {
                "selected": value.get("selected"),
                "level": value.get("level"),
                "reason": value.get("reason"),
                "development_origins": value.get("development_origins"),
                "challenges": value.get("challenges"),
            }
            for key, value in sorted(auto_selection.items())
        },
        "acceptance": {
            "fase5a_pipeline_auto_beats_best_nocov": {
                "passed": len(passing) >= FASE5A_DOMAIN_MINIMUM
                and holdout_forecasts == 0
                and holdout_score_rows == 0,
                "domains": passing,
                "minimum_domains": FASE5A_DOMAIN_MINIMUM,
                "rule": "bootstrap lower bound > 0 and Holm-adjusted DM p < 0.05",
            },
        },
    }
