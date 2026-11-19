"""Phase 4 development-only automatic selection over five pipeline candidates.

The benchmark applies the same rule as the product (pipeline_selection): choose
among candidates with exploration origins only, simplest first, and calibrate the
chosen candidate only when calibration improves development CRPS.
"""

from __future__ import annotations

from collections import defaultdict

from forecast_anything.contracts import ForecastResult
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

# candidate -> (raw variant, calibrated variant). Raw variants for the pipelines
# are the residual-corrected forecasts; calibrated variants come from ACI tuning.
CANDIDATES = {
    "timestral_28m": ("timestral_28m", "timestral_28m_calibrated"),
    "timestral_123m": ("timestral_123m", "timestral_123m_calibrated"),
    "ensemble_timestral_pair": (PAIR_PROVIDER_ID, f"{PAIR_PROVIDER_ID}_calibrated"),
    "pipeline_timestral_28m": (
        "pipeline_timestral_28m_residual",
        "pipeline_timestral_28m_calibrated",
    ),
    "pipeline_timestral_123m": (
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


def _development_scaled_mae(rows, provider):
    """Mean seasonal-naive-scaled MAE over exploration origins only."""
    losses = []
    for row in rows:
        if row["split"] != "exploration":
            continue
        payload = row["derived_forecasts"].get(provider) or row["forecasts"].get(
            provider
        )
        if payload is None:
            continue
        forecast = ForecastResult.model_validate(payload)
        for index, series_id in enumerate(forecast.series_ids):
            scale = _series_scale(row, series_id)
            losses.extend(
                abs(float(actual) - float(predicted)) / scale
                for actual, predicted in zip(
                    row["actual"][index], forecast.point[index], strict=True
                )
            )
    return sum(losses) / len(losses) if losses else None


def _candidate_details(domain, horizon, group_rows, calibration_tuning):
    details = {}
    scores = []
    for name, (raw_variant, calibrated_variant) in CANDIDATES.items():
        mae = _development_scaled_mae(group_rows, raw_variant)
        tuning = calibration_tuning.get(f"{calibrated_variant}:{domain}:{horizon}", {})
        raw_crps = tuning.get("raw_crps")
        selected_crps = tuning.get("selected_crps")
        calibrated = (
            raw_crps is not None
            and selected_crps is not None
            and selected_crps < raw_crps
        )
        crps = selected_crps if calibrated else raw_crps
        details[name] = {
            "mae": mae,
            "crps": crps,
            "calibrated": calibrated,
            "raw_crps": raw_crps,
            "selected_crps": selected_crps,
        }
        scores.append(CandidateScore(name, mae, crps))
    return details, scores


def apply_pipeline_auto_v4(rows, calibration_tuning):
    """Select one candidate per domain and horizon from exploration, apply to selection."""
    groups = defaultdict(list)
    for row in rows:
        groups[(row["domain"], row["horizon"])].append(row)
    decisions = {}
    for (domain, horizon), group_rows in sorted(groups.items()):
        details, scores = _candidate_details(
            domain, horizon, group_rows, calibration_tuning
        )
        chosen = choose_candidate(scores)
        selected = chosen.name if chosen is not None else "timestral_28m"
        raw_variant, calibrated_variant = CANDIDATES[selected]
        use_calibrated = details[selected]["calibrated"]
        variant = calibrated_variant if use_calibrated else raw_variant
        decisions[f"{domain}:{horizon}"] = {
            "selected": selected,
            "variant": variant,
            "calibrated": use_calibrated,
            "rule": "simplest_then_0.5pct",
            "candidates": details,
        }
        for row in group_rows:
            if row["split"] != "selection":
                continue
            payload = row["derived_forecasts"].get(variant) or row["forecasts"].get(
                variant
            )
            if payload is None:
                payload = row["forecasts"]["timestral_28m"]
                variant = "timestral_28m"
            forecast = ForecastResult.model_validate(payload)
            row["derived_forecasts"]["pipeline_auto"] = forecast.model_copy(
                update={
                    "provider_id": "pipeline_auto",
                    "provider_revision": "pipeline-auto-dev-selection-v2",
                    "assumptions": (
                        *forecast.assumptions,
                        f"pipeline_auto selected={selected}; variant={variant}; "
                        "development-only decision",
                    ),
                }
            ).model_dump(mode="json")
    return decisions
