"""Point residual correction pooled across forecast windows and leads."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from math import fsum, isfinite, sqrt
from statistics import fmean

import numpy as np
from numpy.typing import NDArray

from ..contracts import ForecastResult

FeatureVector = tuple[float, ...]


def _require_aware(*times: datetime) -> None:
    if any(time.utcoffset() is None for time in times):
        raise ValueError("availability checks require timezone-aware timestamps")


def _population_std(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    mean = fmean(values)
    return sqrt(max(0.0, fsum((value - mean) ** 2 for value in values) / len(values)))


@dataclass(frozen=True)
class Covariate:
    target: datetime
    available_at: datetime
    values: FeatureVector


def as_of(covariate: Covariate, origin: datetime, target: datetime) -> FeatureVector:
    """Require target alignment and the same inclusive availability as known_future."""
    _require_aware(covariate.target, covariate.available_at, origin, target)
    if covariate.target != target:
        raise ValueError("covariate target does not align with forecast target")
    if covariate.available_at > origin:
        raise ValueError("unavailable covariate at forecast origin")
    return covariate.values


@dataclass(frozen=True)
class Residual:
    series_id: str
    origin: datetime
    target: datetime
    available_at: datetime
    error: float

    def __post_init__(self) -> None:
        _require_aware(self.origin, self.target, self.available_at)
        if not self.origin < self.target <= self.available_at:
            raise ValueError("invalid residual chronology")


def residual_features(
    residuals: Sequence[Residual],
    *,
    series_id: str,
    origin: datetime,
    step: timedelta,
    series_scale: float = 1.0,
) -> FeatureVector:
    """Use normalized, matured residuals on the historical grid."""
    _require_aware(origin)
    if step <= timedelta(0):
        raise ValueError("residual step must be positive")
    if not isfinite(series_scale) or series_scale <= 0:
        raise ValueError("series scale must be finite and positive")
    grid = [origin - lag * step for lag in range(28)]
    by_target: dict[datetime, Residual] = {}
    oldest = grid[-1]
    for row in residuals:
        if (
            row.series_id != series_id
            or row.available_at > origin
            or row.target < oldest
        ):
            continue
        previous = by_target.get(row.target)
        if previous is None or row.origin > previous.origin:
            by_target[row.target] = row
        elif row.origin == previous.origin and row.error != previous.error:
            raise ValueError("conflicting available residuals for the same forecast")
    errors = [
        by_target[time].error / series_scale if time in by_target else None
        for time in grid
    ]
    lags = tuple(errors[lag] or 0.0 for lag in (0, 6, 13))
    recent = [error for error in errors[:7] if error is not None]
    month = [error for error in errors if error is not None]
    return (
        *lags,
        fmean(recent) if recent else 0.0,
        _population_std(recent),
        fmean(month) if month else 0.0,
        _population_std(month),
        len(recent) / 7,
        len(month) / 28,
    )


@dataclass(frozen=True)
class TrainingWindow:
    split: str
    origin: datetime
    available_at: datetime
    features: tuple[FeatureVector, ...]
    errors: tuple[float, ...]
    scales: tuple[float, ...] = ()

    def __post_init__(self) -> None:
        _require_aware(self.origin, self.available_at)
        if self.available_at <= self.origin or not self.errors:
            raise ValueError("training requires a completed forecast window")
        if len(self.features) != len(self.errors):
            raise ValueError("features must align with residual labels")
        if not self.scales:
            object.__setattr__(self, "scales", (1.0,) * len(self.errors))
        if len(self.scales) != len(self.errors) or any(
            not isfinite(scale) or scale <= 0 for scale in self.scales
        ):
            raise ValueError("series scales must align with finite positive labels")


@dataclass(frozen=True)
class RidgeCorrection:
    center: NDArray[np.float64]
    scale: NDArray[np.float64]
    coefficients: NDArray[np.float64]
    intercept: float

    def predict(self, features: Sequence[FeatureVector]) -> NDArray[np.float64]:
        matrix = np.asarray(features, dtype=np.float64)
        if matrix.ndim != 2 or matrix.shape[1:] != self.center.shape:
            raise ValueError("features must match the fitted ridge columns")
        if not np.isfinite(matrix).all():
            raise ValueError("ridge features must be finite")
        prediction: NDArray[np.float64] = (
            matrix - self.center
        ) / self.scale @ self.coefficients + self.intercept
        return prediction


def correct_forecast(
    forecast: ForecastResult,
    correction: RidgeCorrection,
    features: Sequence[FeatureVector],
    series_scales: Sequence[float] | None = None,
) -> ForecastResult:
    """Shift point and marginal quantiles while retaining their representation."""
    if forecast.point is None:
        raise ValueError("residual correction requires a point forecast")
    cells = len(forecast.series_ids) * len(forecast.timestamps)
    if len(features) != cells:
        raise ValueError("features must align with forecast series and horizon cells")
    offsets = correction.predict(features)
    if offsets.shape != (cells,):
        raise ValueError(
            "residual correction must predict one offset per forecast cell"
        )
    scales = np.asarray(
        (1.0,) * len(forecast.series_ids) if series_scales is None else series_scales,
        dtype=np.float64,
    )
    if scales.shape != (len(forecast.series_ids),) or not np.isfinite(scales).all():
        raise ValueError("series scales must align with forecast series")
    if (scales <= 0).any():
        raise ValueError("series scales must be positive")
    shifts = offsets.reshape(len(forecast.series_ids), len(forecast.timestamps))
    shifts = shifts * scales[:, None]
    points = np.asarray(forecast.point, dtype=np.float64) + shifts
    quantiles = None
    if forecast.quantiles is not None:
        levels = sorted(forecast.quantiles, key=float)
        if levels:
            matrices = [
                np.asarray(forecast.quantiles[level], dtype=np.float64) + shifts
                for level in levels
            ]
            repaired = np.maximum.accumulate(np.stack(matrices, axis=-1), axis=-1)
            quantiles = {
                level: tuple(
                    tuple(float(value) for value in row) for row in repaired[:, :, i]
                )
                for i, level in enumerate(levels)
            }
        else:
            quantiles = {}
    return forecast.model_copy(
        update={
            "provider_revision": f"{forecast.provider_revision};residual=ridge-scaled-v2",
            "point": tuple(tuple(float(value) for value in row) for row in points),
            "quantiles": quantiles,
            "assumptions": (*forecast.assumptions, "global ridge residual correction"),
        }
    )


def fit_ridge(
    windows: Sequence[TrainingWindow], *, cutoff: datetime, alpha: float
) -> RidgeCorrection:
    """Fit standardized ridge using only completed development windows.

    Alpha weights the squared coefficient norm against mean squared error.
    The intercept is unpenalized. One row is a forecast origin and lead.
    """
    _require_aware(cutoff)
    if not np.isfinite(alpha) or alpha <= 0:
        raise ValueError("ridge alpha must be finite and positive")
    eligible = [
        row
        for row in windows
        if row.split == "exploration" and row.available_at <= cutoff
    ]
    if not eligible:
        raise ValueError("no mature development windows at fit cutoff")
    matrix = np.asarray([x for row in eligible for x in row.features], dtype=np.float64)
    labels = np.asarray(
        [
            y / scale
            for row in eligible
            for y, scale in zip(row.errors, row.scales, strict=True)
        ],
        dtype=np.float64,
    )
    if (
        matrix.ndim != 2
        or not np.isfinite(matrix).all()
        or not np.isfinite(labels).all()
    ):
        raise ValueError("ridge training features and residuals must be finite")
    center, scale = matrix.mean(axis=0), matrix.std(axis=0)
    scale[scale == 0] = 1.0
    normalized = (matrix - center) / scale
    intercept = float(labels.mean())
    coefficients = np.linalg.solve(
        normalized.T @ normalized + len(labels) * alpha * np.eye(matrix.shape[1]),
        normalized.T @ (labels - intercept),
    )
    return RidgeCorrection(center, scale, coefficients, intercept)


def residual_safety_gate(
    windows: Sequence[TrainingWindow],
    *,
    cutoff: datetime,
    alpha: float,
    origin_count: int = 5,
    required_improvement_fraction: float = 0.6,
) -> dict:
    """Accept correction only after a rolling, mature five-origin MAE check."""
    _require_aware(cutoff)
    if origin_count < 5 or not 0 < required_improvement_fraction <= 1:
        raise ValueError("residual gate needs at least five origins and valid fraction")
    ordered = sorted(
        (
            row
            for row in windows
            if row.split == "exploration"
            and row.origin < cutoff
            and row.available_at <= cutoff
        ),
        key=lambda row: (row.origin, row.available_at),
    )
    origins = sorted({row.origin for row in ordered})
    assessment_origins = origins[-origin_count:]
    if len(assessment_origins) < origin_count:
        return {
            "apply": False,
            "reason": "insufficient_mature_development_origins",
            "assessment_origins": len(assessment_origins),
            "required_origins": origin_count,
        }

    base_losses = []
    corrected_losses = []
    improvements = []
    for origin in assessment_origins:
        assessment = [row for row in ordered if row.origin == origin]
        training = [
            row for row in ordered if row.origin < origin and row.available_at <= origin
        ]
        try:
            estimator = fit_ridge(training, cutoff=origin, alpha=alpha)
        except (ValueError, np.linalg.LinAlgError):
            return {
                "apply": False,
                "reason": "insufficient_mature_training",
                "assessment_origins": len(assessment_origins),
                "failed_origin": origin.isoformat(),
                "required_origins": origin_count,
            }
        base_origin: list[float] = []
        corrected_origin: list[float] = []
        for row in assessment:
            offsets = estimator.predict(row.features)
            base_origin.extend(
                abs(error / scale)
                for error, scale in zip(row.errors, row.scales, strict=True)
            )
            corrected_origin.extend(
                abs(error / scale - offset)
                for error, offset, scale in zip(
                    row.errors, offsets, row.scales, strict=True
                )
            )
        if not base_origin:
            continue
        base_mae = float(np.mean(base_origin))
        corrected_mae = float(np.mean(corrected_origin))
        base_losses.extend(base_origin)
        corrected_losses.extend(corrected_origin)
        improvements.append(base_mae - corrected_mae)

    if len(improvements) < origin_count:
        return {
            "apply": False,
            "reason": "empty_mature_development_origin",
            "assessment_origins": len(improvements),
            "required_origins": origin_count,
        }
    mean_improvement = float(np.mean(improvements))
    improved_origins = sum(value > 0 for value in improvements)
    improvement_fraction = improved_origins / len(improvements)
    apply = (
        mean_improvement > 0 and improvement_fraction >= required_improvement_fraction
    )
    return {
        "apply": apply,
        "reason": "rolling_development_mae_improved"
        if apply
        else "rolling_development_mae_not_improved",
        "origin_count": len(improvements),
        "improved_origins": improved_origins,
        "improvement_fraction": improvement_fraction,
        "mean_improvement": mean_improvement,
        "base_mae": float(np.mean(base_losses)),
        "corrected_mae": float(np.mean(corrected_losses)),
        "cutoff": cutoff.isoformat(),
    }
