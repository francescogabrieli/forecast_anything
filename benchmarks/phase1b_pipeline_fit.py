"""Causal global ensembles and development-only residual correction."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime

import numpy as np

from forecast_anything.contracts import ForecastResult, Observation, Snapshot
from forecast_anything.evaluation.residual_correction import (
    Residual,
    RidgeCorrection,
    TrainingWindow,
    correct_forecast,
    fit_ridge,
    residual_safety_gate,
)
from forecast_anything.evaluation.residual_features import build_residual_feature_grid
from forecast_anything.providers.base import frequency_step
from forecast_anything.providers.ensemble import combine_forecasts

from .phase1b_m5_features import M5_COVARIATE_IDS

ENSEMBLES = {
    "ensemble_statistical": ("ets", "theta", "autoarima"),
    "ensemble_timestral_28m": ("timestral_28m", "ets", "theta", "autoarima"),
    "ensemble_timestral_123m": ("timestral_123m", "ets", "theta", "autoarima"),
}
RESIDUAL_VARIANTS = {
    "ensemble_timestral_28m": "pipeline_timestral_28m_residual",
    "ensemble_timestral_123m": "pipeline_timestral_123m_residual",
}
ALPHAS = (0.001, 0.01, 0.1, 1.0, 10.0)


def _date(row):
    return datetime.fromisoformat(row["origin"]).astimezone(UTC)


def _available_at(row):
    return max(
        datetime.fromisoformat(value).astimezone(UTC)
        for series in row["actual_available_at"]
        for value in series
    )


def _row_key(row):
    return row["dataset"], row["split"], row["origin"], tuple(row["series_ids"])


def _training_example(row, members):
    forecasts = row["forecasts"]
    return {
        "origin": row["origin"],
        "weight_cache_key": (
            f"{row['domain']}|{row['horizon']}|{row['dataset']}|{row['origin']}|"
            f"{','.join(row['series_ids'])}"
        ),
        "available_at": _available_at(row).isoformat(),
        "series_ids": row["series_ids"],
        "series_scales": [
            _series_scale(row, series_id) for series_id in row["series_ids"]
        ],
        "predictions": {name: forecasts[name]["point"] for name in members},
        "actual": row["actual"],
    }


def _series_scale(row, series_id):
    value = row.get("series_context", {}).get(series_id, {}).get("history_scale")
    return float(value) if value is not None and value > 0 else 1.0


def _cell_scales(row, forecast):
    return tuple(
        _series_scale(row, series_id)
        for series_id in forecast.series_ids
        for _ in forecast.timestamps
    )


def _prior_examples(rows, current, members):
    origin = _date(current)
    return [
        _training_example(row, members)
        for row in rows
        if row["domain"] == current["domain"]
        and row["horizon"] == current["horizon"]
        and row["split"] == "exploration"
        and _date(row) < origin
        and _available_at(row) <= origin
    ]


def build_ensemble_forecasts(rows):
    """Use development-only matched out-of-sample examples for domain weights."""
    ordered = sorted(
        rows,
        key=lambda row: (
            row["domain"],
            row["horizon"],
            0 if row["split"] == "exploration" else 1,
            row["origin"],
            row["dataset"],
        ),
    )
    for row in ordered:
        row.setdefault("derived_forecasts", {})
        for name, members in ENSEMBLES.items():
            examples = _prior_examples(ordered, row, members)
            forecasts = {
                member: ForecastResult.model_validate(row["forecasts"][member])
                for member in members
            }
            combined = combine_forecasts(
                forecasts,
                strategy="stacking",
                training_examples=examples,
                weight_scope="global",
                series_scales=tuple(
                    _series_scale(row, series_id)
                    for series_id in next(iter(forecasts.values())).series_ids
                ),
                provider_id=name,
            )
            row["derived_forecasts"][name] = combined.model_dump(mode="json")
    return ordered


def _known_future(row):
    values = row.get("known_future", {})
    observations = []
    origin = _date(row)
    for target, covariates in values.items():
        event_time = datetime.fromisoformat(target).astimezone(UTC)
        for series_id, value in covariates.items():
            observations.append(
                Observation(
                    series_id=series_id,
                    event_time=event_time,
                    available_at=origin,
                    revision="phase1b-m5-known-v1",
                    value=float(value),
                    unit="feature",
                )
            )
    if not observations:
        return None
    return Snapshot(
        snapshot_id="phase1b-known-future",
        as_of=origin,
        observations=tuple(observations),
        assumptions=("available_at filtered at forecast origin",),
    )


def _history(row):
    result = defaultdict(list)
    for series_id, context in row["series_context"].items():
        for item in context["recent_history"]:
            result[series_id].append(
                Observation(
                    series_id=series_id,
                    event_time=datetime.fromisoformat(item["event_time"]),
                    available_at=datetime.fromisoformat(item["available_at"]),
                    revision="phase1b-history-v1",
                    value=item["value"],
                    unit=item["unit"],
                )
            )
    return result


def _features(row, forecast, residuals):
    origin = _date(row)
    step = frequency_step(row["frequency"])
    histories = _history(row)
    known = _known_future(row)
    if isinstance(residuals, Mapping):
        residuals_by_series = residuals
    else:
        residuals_by_series = defaultdict(lambda: defaultdict(list))
        for residual in residuals:
            residuals_by_series[residual.series_id][residual.target].append(residual)
    covariates = M5_COVARIATE_IDS if row["dataset"] == "m5_hierarchy" else ()
    result = []
    for series_id in forecast.series_ids:
        result.extend(
            build_residual_feature_grid(
                histories[series_id],
                series_id=series_id,
                origin=origin,
                targets=forecast.timestamps,
                step=step,
                residuals=tuple(
                    residual
                    for lag in range(28)
                    for residual in residuals_by_series.get(series_id, {}).get(
                        origin - lag * step, ()
                    )
                    if residual.available_at <= origin
                ),
                known_future=known,
                covariate_ids=covariates,
                holiday_calendar="US" if row["dataset"] == "m5_hierarchy" else "none",
                series_scale=_series_scale(row, series_id),
                horizon=row["horizon"],
            )
        )
    return tuple(result)


def _residual_rows(row, forecast):
    residuals = []
    for series_index, series_id in enumerate(forecast.series_ids):
        for lead, target in enumerate(forecast.timestamps):
            residuals.append(
                Residual(
                    series_id,
                    _date(row),
                    target,
                    datetime.fromisoformat(
                        row["actual_available_at"][series_index][lead]
                    ).astimezone(UTC),
                    float(row["actual"][series_index][lead])
                    - forecast.point[series_index][lead],
                )
            )
    return residuals


def _development_windows(rows, base_name):
    residuals = defaultdict(lambda: defaultdict(list))
    features_by_key = {}
    windows = defaultdict(list)

    def group_key(row):
        return row["domain"], row["horizon"]

    development = sorted(
        (row for row in rows if row["split"] in {"exploration", "selection"}),
        key=lambda row: (group_key(row), row["origin"], row["dataset"]),
    )
    for row in development:
        forecast = ForecastResult.model_validate(row["derived_forecasts"][base_name])
        features = _features(row, forecast, residuals)
        features_by_key[_row_key(row)] = features
        if row["split"] == "exploration":
            errors = tuple(
                float(actual) - float(predicted)
                for actual_row, predicted_row in zip(
                    row["actual"], forecast.point, strict=True
                )
                for actual, predicted in zip(actual_row, predicted_row, strict=True)
            )
            windows[group_key(row)].append(
                TrainingWindow(
                    "exploration",
                    _date(row),
                    _available_at(row),
                    features,
                    errors,
                    scales=_cell_scales(row, forecast),
                )
            )
        for residual in _residual_rows(row, forecast):
            residuals[residual.series_id][residual.target].append(residual)
    return features_by_key, windows


def _tune_alpha(windows):
    ordered = sorted(windows, key=lambda row: (row.origin, row.available_at))
    origins = sorted({row.origin for row in ordered})
    if len(origins) < 5:
        return 0.1, {"status": "fixed_insufficient_development", "scores": {}}
    cutoff = origins[max(1, int(len(origins) * 0.75))]
    training = [row for row in ordered if row.origin < cutoff]
    assessment = [row for row in ordered if row.origin >= cutoff]
    scores = {}
    for alpha in ALPHAS:
        try:
            estimator = fit_ridge(training, cutoff=cutoff, alpha=alpha)
            losses = [
                abs(error / scale - correction)
                for row in assessment
                for error, scale, correction in zip(
                    row.errors,
                    row.scales,
                    estimator.predict(row.features),
                    strict=True,
                )
            ]
            if losses:
                scores[alpha] = float(np.mean(losses))
        except (ValueError, np.linalg.LinAlgError):
            continue
    selected = min(scores, key=scores.get) if scores else 0.1
    return selected, {
        "status": "development_tuned" if scores else "fixed_insufficient_development",
        "cutoff": cutoff.isoformat(),
        "scores": {str(key): value for key, value in scores.items()},
    }


def _development_gate(windows, alpha, cutoff):
    """Require a mature rolling benefit on the latest five origins."""
    return residual_safety_gate(windows, cutoff=cutoff, alpha=alpha)


def _fallback(feature_count):
    return RidgeCorrection(
        np.zeros(feature_count),
        np.ones(feature_count),
        np.zeros(feature_count),
        0.0,
    )


def build_residual_forecasts(rows):
    """Fit global Ridge on mature development residuals; shift all quantiles."""
    tuning = {}
    for ensemble_name, variant_name in RESIDUAL_VARIANTS.items():
        features_by_key = {}
        windows_by_group = {}
        for group in sorted({(row["domain"], row["horizon"]) for row in rows}):
            group_rows = [
                row
                for row in rows
                if row["domain"] == group[0] and row["horizon"] == group[1]
            ]
            subset, windows = _development_windows(group_rows, ensemble_name)
            features_by_key.update(subset)
            windows_by_group[group] = windows[group]
            alpha, detail = _tune_alpha(windows[group])
            selection_origins = [
                _date(row) for row in group_rows if row["split"] == "selection"
            ]
            gate_cutoff = (
                min(selection_origins)
                if selection_origins
                else max(
                    (row.available_at for row in windows[group]),
                    default=datetime.min.replace(tzinfo=UTC),
                )
            )
            gate = _development_gate(windows[group], alpha, gate_cutoff)
            tuning[f"{variant_name}:{group[0]}:{group[1]}"] = {
                "alpha": alpha,
                "safety_gate": gate,
                **detail,
            }

        corrections_by_cutoff = {}
        for row in sorted(
            (item for item in rows if item["split"] in {"exploration", "selection"}),
            key=lambda item: (item["origin"], item["dataset"]),
        ):
            group = (row["domain"], row["horizon"])
            forecast = ForecastResult.model_validate(
                row["derived_forecasts"][ensemble_name]
            )
            feature_rows = features_by_key.get(_row_key(row))
            if feature_rows is None:
                residuals = _prior_residuals(rows, row, ensemble_name)
                feature_rows = _features(row, forecast, residuals)
                features_by_key[_row_key(row)] = feature_rows
            alpha = tuning[f"{variant_name}:{group[0]}:{group[1]}"]["alpha"]
            cutoff = _date(row)
            if cutoff not in corrections_by_cutoff:
                try:
                    corrections_by_cutoff[cutoff] = fit_ridge(
                        windows_by_group[group], cutoff=cutoff, alpha=alpha
                    )
                except (ValueError, np.linalg.LinAlgError):
                    corrections_by_cutoff[cutoff] = _fallback(len(feature_rows[0]))
            correction = corrections_by_cutoff[cutoff]
            gate = tuning[f"{variant_name}:{group[0]}:{group[1]}"]["safety_gate"]
            corrected = (
                correct_forecast(
                    forecast,
                    correction,
                    feature_rows,
                    tuple(_series_scale(row, name) for name in forecast.series_ids),
                )
                if gate["apply"]
                else forecast
            )
            row.setdefault("residual_correction_gate", {})[variant_name] = gate
            row["derived_forecasts"][variant_name] = corrected.model_dump(mode="json")
    return tuning


def _prior_residuals(rows, current, ensemble_name):
    origin = _date(current)
    return [
        Residual(
            item["series_id"],
            datetime.fromisoformat(item["origin"]).astimezone(UTC),
            datetime.fromisoformat(item["target"]).astimezone(UTC),
            datetime.fromisoformat(item["available_at"]).astimezone(UTC),
            item["error"],
        )
        for prior in rows
        if prior["domain"] == current["domain"]
        and prior["horizon"] == current["horizon"]
        and prior["split"] in {"exploration", "selection"}
        and _date(prior) < origin
        for item in _residual_dicts(prior, ensemble_name)
    ]


def _residual_dicts(row, ensemble_name):
    forecast = ForecastResult.model_validate(row["derived_forecasts"][ensemble_name])
    return [
        {
            "series_id": series_id,
            "origin": _date(row).isoformat(),
            "target": target.isoformat(),
            "available_at": row["actual_available_at"][series_index][lead],
            "error": float(row["actual"][series_index][lead])
            - forecast.point[series_index][lead],
        }
        for series_index, series_id in enumerate(forecast.series_ids)
        for lead, target in enumerate(forecast.timestamps)
    ]
