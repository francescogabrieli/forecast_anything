"""Causal rolling development forecasts and residual correction fitting."""

from collections.abc import Sequence
from datetime import UTC, datetime

import numpy as np

from ..contracts import ForecastRequest, ForecastResult, Snapshot
from ..evaluation.conformal import ANCHORS, CalibrationCell
from ..evaluation.residual_correction import (
    Residual,
    RidgeCorrection,
    TrainingWindow,
    correct_forecast,
    fit_ridge,
)
from ..evaluation.residual_features import build_residual_features
from ..providers.base import frequency_step, observation_grid
from .pipeline_options import PipelineOptions

PIPELINE_REVISION = "seasonal-timestral-ensemble-ridge-aci-v1"


def _origin(example: dict) -> datetime:
    return datetime.fromisoformat(example["origin"]).astimezone(UTC)


def _features_for_origin(
    request: ForecastRequest,
    series_ids: tuple[str, ...],
    timestamps: tuple[datetime, ...],
    origin: datetime,
    residuals: Sequence[Residual],
    options: PipelineOptions,
) -> tuple[tuple[float, ...], ...]:
    history = tuple(
        observation
        for observation in request.snapshot.observations
        if observation.event_time.astimezone(UTC) <= origin
        and observation.available_at.astimezone(UTC) <= origin
    )
    known = None
    if request.known_future is not None:
        future = tuple(
            observation
            for observation in request.known_future.observations
            if observation.series_id in options.covariate_ids
            and observation.event_time.astimezone(UTC) in timestamps
            and observation.available_at.astimezone(UTC) <= origin
        )
        known = Snapshot(
            snapshot_id=f"pipeline-known-{origin.isoformat()}",
            as_of=origin,
            observations=future,
            assumptions=(),
        )
    step = frequency_step(request.frequency)
    return tuple(
        build_residual_features(
            history,
            series_id=series_id,
            origin=origin,
            target=target,
            step=step,
            residuals=residuals,
            known_future=known,
            covariate_ids=options.covariate_ids,
            holiday_calendar=options.holiday_calendar,
        )
        for series_id in series_ids
        for target in timestamps
    )


def _base_forecast(
    request: ForecastRequest, example: dict, units: tuple[str, ...]
) -> ForecastResult:
    origin = _origin(example)
    step = frequency_step(request.frequency)
    timestamps = tuple(origin + step * (index + 1) for index in range(request.horizon))
    quantiles = example["combined_quantiles"]
    return ForecastResult(
        provider_id="pipeline",
        provider_revision=PIPELINE_REVISION,
        series_ids=tuple(example["series_ids"]),
        timestamps=timestamps,
        units=units,
        point=tuple(
            tuple(float(value) for value in row) for row in example["combined"]
        ),
        quantiles=(
            {
                level: tuple(tuple(float(value) for value in row) for row in matrix)
                for level, matrix in quantiles.items()
            }
            if quantiles is not None
            else None
        ),
        paths=None,
        sample_group_id=None,
        assumptions=("causal rolling development forecast",),
    )


def _fallback_correction(feature_count: int) -> RidgeCorrection:
    return RidgeCorrection(
        center=np.zeros(feature_count),
        scale=np.ones(feature_count),
        coefficients=np.zeros(feature_count),
        intercept=0.0,
    )


def _quantile_cell(
    forecast: ForecastResult, series_index: int, lead: int
) -> np.ndarray:
    if forecast.quantiles is None or len(forecast.quantiles) < 2:
        raise ValueError("calibration requires marginal quantiles")
    levels = sorted((float(level) for level in forecast.quantiles), key=float)
    source = {float(level): matrix for level, matrix in forecast.quantiles.items()}
    values = np.asarray(
        [source[level][series_index][lead] for level in levels], dtype=np.float64
    )
    return np.interp(ANCHORS, levels, values, left=values[0], right=values[-1])


def build_development_outputs(
    request: ForecastRequest,
    examples: Sequence[dict],
    options: PipelineOptions,
    current_timestamps: tuple[datetime, ...],
) -> tuple[RidgeCorrection | None, tuple[tuple[float, ...], ...], dict]:
    """Cross-fit correction and return corrected causal outputs for calibration."""
    groups, _ = observation_grid(request.snapshot, request.frequency)
    series_ids = tuple(sorted(groups))
    units = tuple(groups[name][0].unit for name in series_ids)
    training_windows: list[TrainingWindow] = []
    residuals: list[Residual] = []
    calibration: dict[tuple[int, int], list[tuple[CalibrationCell, np.ndarray]]] = {}
    mature_examples = sorted(examples, key=lambda item: item["origin"])
    for index, example in enumerate(mature_examples):
        origin = _origin(example)
        available_at = max(
            datetime.fromisoformat(value).astimezone(UTC)
            for row in example["actual_available_at"]
            for value in row
        )
        base = _base_forecast(request, example, units)
        features = _features_for_origin(
            request, series_ids, base.timestamps, origin, residuals, options
        )
        errors = tuple(
            float(actual) - float(prediction)
            for actual_row, prediction_row in zip(
                example["actual"], example["combined"], strict=True
            )
            for actual, prediction in zip(actual_row, prediction_row, strict=True)
        )
        if options.residual_correction:
            try:
                correction = fit_ridge(
                    training_windows, cutoff=origin, alpha=options.residual_alpha
                )
            except ValueError:
                correction = _fallback_correction(len(features[0]))
            corrected = correct_forecast(base, correction, features)
        else:
            corrected = base
        for series_index, series_id in enumerate(series_ids):
            for lead, target in enumerate(base.timestamps):
                actual = float(example["actual"][series_index][lead])
                cell_available = datetime.fromisoformat(
                    example["actual_available_at"][series_index][lead]
                ).astimezone(UTC)
                error = actual - float(example["combined"][series_index][lead])
                residuals.append(
                    Residual(series_id, origin, target, cell_available, error)
                )
                try:
                    quantiles = _quantile_cell(corrected, series_index, lead)
                except ValueError:
                    continue
                split = (
                    "exploration"
                    if index < max(10, len(mature_examples) // 2)
                    else "selection"
                )
                cell = CalibrationCell(
                    split=split,
                    origin=origin,
                    target=target,
                    available_at=cell_available,
                    quantiles=quantiles,
                    actual=actual,
                )
                calibration.setdefault((series_index, lead), []).append(
                    (cell, quantiles)
                )
        training_windows.append(
            TrainingWindow(
                split="exploration",
                origin=origin,
                available_at=available_at,
                features=features,
                errors=errors,
            )
        )
    current_origin = request.snapshot.as_of.astimezone(UTC)
    current_features = _features_for_origin(
        request, series_ids, current_timestamps, current_origin, residuals, options
    )
    correction = None
    if options.residual_correction and current_features:
        try:
            correction = fit_ridge(
                training_windows, cutoff=current_origin, alpha=options.residual_alpha
            )
        except ValueError:
            correction = _fallback_correction(len(current_features[0]))
    return correction, current_features, calibration
