"""Phase 5 development-only selection over benchmark candidates.

The benchmark applies the product rule (pipeline_selection): level 1 single
Timestral members, level 2 the 28M/123M pair and the covariate-v2 variants, level 3
full pipelines. Losses and CRPS come from exploration origins only; the selection
bootstrap is the shared one, with a fixed seed.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import asdict

import numpy as np

from forecast_anything.contracts import ForecastResult
from forecast_anything.evaluation.conformal import quantile_crps
from forecast_anything.providers.ensemble_pair import (
    PAIR_MEMBERS,
    PAIR_PROVIDER_ID,
    pair_forecast,
)
from forecast_anything.providers.pipeline_selection import (
    CandidateScore,
    choose_candidate,
)

from .phase1b_pipeline_fit import _prior_examples, _series_scale
from .phase1b_scoring import _quantile_matrix

SELECTION_REVISION = "pipeline-auto-dev-selection-v4"
# candidate -> (level, raw variant, calibrated variant or None)
CANDIDATES = {
    "timestral_28m": (1, "timestral_28m", "timestral_28m_calibrated"),
    "timestral_123m": (1, "timestral_123m", "timestral_123m_calibrated"),
    "ensemble_timestral_pair": (2, PAIR_PROVIDER_ID, f"{PAIR_PROVIDER_ID}_calibrated"),
    "timestral_28m_cov_v2": (2, "timestral_28m_cov_v2", None),
    "timestral_123m_cov_v2": (2, "timestral_123m_cov_v2", None),
    "pipeline_timestral_28m": (
        3,
        "pipeline_timestral_28m_residual",
        "pipeline_timestral_28m_calibrated",
    ),
    "pipeline_timestral_123m": (
        3,
        "pipeline_timestral_123m_residual",
        "pipeline_timestral_123m_calibrated",
    ),
}


def build_pair_forecasts(rows):
    """Add the causal 28M/123M pair; weights use only prior development origins."""
    for row in rows:
        row.setdefault("derived_forecasts", {})
        forecasts = {
            name: ForecastResult.model_validate(row["forecasts"][name])
            for name in PAIR_MEMBERS
        }
        reference = next(iter(forecasts.values()))
        scales = tuple(
            _series_scale(row, series_id) for series_id in reference.series_ids
        )
        forecast, _ = pair_forecast(
            forecasts, _prior_examples(rows, row, PAIR_MEMBERS), scales
        )
        row["derived_forecasts"][PAIR_PROVIDER_ID] = forecast.model_dump(mode="json")
    return rows


def _forecast(row, provider) -> ForecastResult | None:
    payload = row["derived_forecasts"].get(provider) or row["forecasts"].get(provider)
    return None if payload is None else ForecastResult.model_validate(payload)


def development_losses(rows, provider) -> dict[tuple[str, str], float]:
    """Mean scaled absolute error per (dataset:series, origin) over exploration rows."""
    losses = {}
    for row in rows:
        if row["split"] != "exploration":
            continue
        forecast = _forecast(row, provider)
        if forecast is None:
            continue
        for index, series_id in enumerate(forecast.series_ids):
            scale = _series_scale(row, series_id)
            errors = [
                abs(float(actual) - float(predicted)) / scale
                for actual, predicted in zip(
                    row["actual"][index], forecast.point[index], strict=True
                )
            ]
            key = (f"{row['dataset']}:{series_id}", row["origin"])
            losses[key] = sum(errors) / len(errors)
    return losses


def development_crps(rows, provider) -> float | None:
    """Mean quantile CRPS over exploration rows, computed on raw quantiles."""
    values = []
    for row in rows:
        if row["split"] != "exploration":
            continue
        forecast = _forecast(row, provider)
        if forecast is None or forecast.quantiles is None:
            continue
        levels, matrix = _quantile_matrix(forecast)
        observed = np.asarray(row["actual"], dtype=np.float64)
        values.append(float(np.mean(quantile_crps(levels, matrix, observed))))
    return float(np.mean(values)) if values else None


def _candidate_details(domain, horizon, group_rows, calibration_tuning):
    details = {}
    scores = []
    for name, (level, raw_variant, calibrated_variant) in CANDIDATES.items():
        losses = development_losses(group_rows, raw_variant)
        if not losses:
            continue
        raw_crps = development_crps(group_rows, raw_variant)
        tuning = (
            calibration_tuning.get(f"{calibrated_variant}:{domain}:{horizon}", {})
            if calibrated_variant
            else {}
        )
        tuned_raw = tuning.get("raw_crps")
        selected_crps = tuning.get("selected_crps")
        calibrated = (
            tuned_raw is not None
            and selected_crps is not None
            and selected_crps < tuned_raw
        )
        crps = raw_crps
        details[name] = {
            "level": level,
            "variant": raw_variant,
            "mae": sum(losses.values()) / len(losses),
            "crps": crps,
            "raw_crps": raw_crps,
            "crps_used_for_rule": "raw",
            "calibrated": calibrated,
            "selected_crps": selected_crps,
            "tuned_raw_crps": tuned_raw,
        }
        scores.append(CandidateScore(name, level, losses, crps))
    return details, scores


def apply_pipeline_auto(rows, calibration_tuning):
    """Select one candidate per domain and horizon from exploration, apply to selection."""
    groups = defaultdict(list)
    for row in rows:
        groups[(row["domain"], row["horizon"])].append(row)
    decisions = {}
    for (domain, horizon), group_rows in sorted(groups.items()):
        details, scores = _candidate_details(
            domain, horizon, group_rows, calibration_tuning
        )
        stride = min(
            (row["stride"] for row in group_rows if row["split"] == "exploration"),
            default=1,
        )
        decision = choose_candidate(scores, horizon=horizon, stride=stride)
        selected = decision.chosen.name if decision else "timestral_28m"
        _, raw_variant, calibrated_variant = CANDIDATES[selected]
        use_calibrated = bool(details.get(selected, {}).get("calibrated"))
        variant = (
            calibrated_variant
            if use_calibrated and calibrated_variant is not None
            else raw_variant
        )
        decisions[f"{domain}:{horizon}"] = {
            "selected": selected,
            "level": CANDIDATES[selected][0],
            "variant": variant,
            "calibrated": use_calibrated,
            "rule": "significance_consistent_blocks_then_crps",
            "development_origins": decision.origins if decision else 0,
            "reason": decision.reason if decision else "no_scored_candidate",
            "reliability": decision.reliability if decision else "low",
            "reliability_reason": (
                decision.reliability_reason if decision else "no_scored_candidate"
            ),
            "blocks_won": decision.blocks_won if decision else 0,
            "runner_up": decision.runner_up if decision else None,
            "margin_lower": decision.margin_lower if decision else None,
            "challenges": [asdict(item) for item in decision.challenges]
            if decision
            else [],
            "candidates": details,
        }
        for row in group_rows:
            if row["split"] != "selection":
                continue
            forecast = _forecast(row, variant)
            if forecast is None:
                variant = "timestral_28m"
                forecast = _forecast(row, variant)
            row["derived_forecasts"]["pipeline_auto"] = forecast.model_copy(
                update={
                    "provider_id": "pipeline_auto",
                    "provider_revision": SELECTION_REVISION,
                    "assumptions": (
                        *forecast.assumptions,
                        f"pipeline_auto selected={selected}; variant={variant}; "
                        "development-only decision",
                    ),
                }
            ).model_dump(mode="json")
    return decisions
