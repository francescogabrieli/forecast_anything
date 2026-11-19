"""CQR and delayed adaptive miscoverage control for marginal quantiles."""

from dataclasses import dataclass
from datetime import datetime
from heapq import heappop, heappush
from math import isfinite

import numpy as np

LEVELS = (0.5, 0.8, 0.9)
MIS_COVERAGE = (0.5, 0.2, 0.1)
LOWER = (0.25, 0.1, 0.05)
UPPER = (0.75, 0.9, 0.95)
ANCHORS = (0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95)


def _aware(*timestamps: datetime) -> None:
    if any(value.utcoffset() is None for value in timestamps):
        raise ValueError("calibration requires timezone-aware timestamps")


@dataclass(frozen=True)
class CalibrationCell:
    split: str
    origin: datetime
    target: datetime
    available_at: datetime
    quantiles: np.ndarray
    actual: float
    scale: float = 1.0

    def __post_init__(self) -> None:
        _aware(self.origin, self.target, self.available_at)
        if self.split not in ("exploration", "selection"):
            raise ValueError("holdout cannot enter calibration")
        if not self.origin < self.target <= self.available_at:
            raise ValueError("invalid outcome chronology")
        if not isfinite(self.actual) or not isfinite(self.scale) or self.scale <= 0:
            raise ValueError("calibration outcome must be finite")


class QuantileGrid:
    """A common provider grid containing all requested central interval bounds."""

    def __init__(self, levels: tuple[float, ...]) -> None:
        if (
            not set(ANCHORS) <= set(levels)
            or tuple(sorted(set(levels))) != levels
            or not 0 < levels[0] < levels[-1] < 1
        ):
            raise ValueError(
                "quantile grid must be strictly ordered and contain interval anchors"
            )
        self.levels = levels
        self.low = np.array([levels.index(level) for level in LOWER])
        self.high = np.array([levels.index(level) for level in UPPER])
        self.anchors = np.array([levels.index(level) for level in ANCHORS])
        self.median = levels.index(0.5)

    def validate(self, values: np.ndarray) -> None:
        if (
            values.shape != (len(self.levels),)
            or not np.isfinite(values).all()
            or (np.diff(values) < 0).any()
        ):
            raise ValueError("invalid or crossing forecast quantiles")

    def scale(self, values: np.ndarray) -> float:
        return max(
            float(values[self.high[-1]] - values[self.low[-1]]),
            abs(float(values[self.median])) * 1e-6,
            1e-12,
        )

    def scores(self, values: np.ndarray, actual: float) -> np.ndarray:
        self.validate(values)
        return np.maximum(
            values[self.low] - actual, actual - values[self.high]
        ) / self.scale(values)

    def adjust(self, values: np.ndarray, offsets) -> np.ndarray:
        self.validate(values)
        correction = np.asarray(offsets, dtype=float) * self.scale(values)
        median = values[self.median]
        lower = np.minimum.accumulate(np.minimum(values[self.low] - correction, median))
        upper = np.maximum.accumulate(
            np.maximum(values[self.high] + correction, median)
        )
        adjusted_anchors = np.r_[lower[::-1], median, upper]
        # Interpolate shifts between anchors, extending the nearest shift to each tail.
        shifted = values + np.interp(
            self.levels, ANCHORS, adjusted_anchors - values[self.anchors]
        )
        # Keep all calibrated anchors fixed when repairing intermediate crossings.
        for start, end in zip(self.anchors[:-1], self.anchors[1:], strict=True):
            shifted[start + 1 : end] = np.maximum.accumulate(
                np.clip(shifted[start + 1 : end], shifted[start], shifted[end])
            )
        shifted[: self.median + 1] = np.minimum.accumulate(
            shifted[: self.median + 1][::-1]
        )[::-1]
        shifted[self.median :] = np.maximum.accumulate(shifted[self.median :])
        return shifted


def fit_scores(
    grid: QuantileGrid, cells: list[CalibrationCell], cutoff: datetime
) -> np.ndarray:
    """Use only matured development labels. Call separately for each lead."""
    _aware(cutoff)
    scores = [
        grid.scores(cell.quantiles, cell.actual)
        for cell in cells
        if cell.split == "exploration" and cell.available_at <= cutoff
    ]
    return np.sort(np.asarray(scores).reshape(-1, len(LEVELS)), axis=0).T


def cqr_offsets(scores: np.ndarray, alpha=MIS_COVERAGE) -> np.ndarray:
    """Finite-sample CQR order statistics (one row per central interval)."""
    count = scores.shape[1]
    ranks = np.ceil((count + 1) * (1 - np.asarray(alpha)) - 1e-12).astype(int)
    if scores.shape[0] != len(LEVELS) or (ranks <= 0).any() or (ranks > count).any():
        raise ValueError("insufficient development support for requested CQR rank")
    return scores[np.arange(len(LEVELS)), ranks - 1]


class AdaptiveCQR:
    """Delayed, bounded ACI over fixed development score distributions."""

    def __init__(self, grid: QuantileGrid, scores: np.ndarray, *, gamma: float) -> None:
        if not isfinite(gamma) or gamma <= 0:
            raise ValueError("gamma must be finite and positive")
        cqr_offsets(scores)
        self.grid = grid
        self.scores = scores.copy()
        self.gamma = gamma
        self.alpha = np.array(MIS_COVERAGE)
        self.update_count = 0
        self.last_origin: datetime | None = None
        self._pending: list[tuple[datetime, datetime, float, np.ndarray]] = []
        self._queued = False

    def issue(self, origin: datetime, values: np.ndarray) -> np.ndarray:
        _aware(origin)
        if self.last_origin is not None and origin <= self.last_origin:
            raise ValueError("adaptive issuance must be strictly chronological")
        self.grid.validate(values)
        while self._pending and self._pending[0][0] <= origin:
            _, _, actual, issued = heappop(self._pending)
            missed = (actual < issued[self.grid.low]) | (
                actual > issued[self.grid.high]
            )
            self.alpha = np.clip(
                self.alpha + self.gamma * (np.array(MIS_COVERAGE) - missed),
                1 / (self.scores.shape[1] + 1),
                self.scores.shape[1] / (self.scores.shape[1] + 1),
            )
            self.update_count += 1
        prediction = self.grid.adjust(values, cqr_offsets(self.scores, self.alpha))
        self.last_origin = origin
        self._queued = False
        return prediction

    def enqueue(self, cell: CalibrationCell, issued: np.ndarray) -> None:
        """Queue development/validation feedback; reserved holdout is rejected."""
        if (
            cell.split not in ("exploration", "selection")
            or cell.origin != self.last_origin
            or self._queued
        ):
            raise ValueError("feedback must match one newly issued scorable cell")
        self.grid.validate(issued)
        heappush(
            self._pending, (cell.available_at, cell.origin, cell.actual, issued.copy())
        )
        self._queued = True


def quantile_crps(levels: tuple[float, ...], quantiles: np.ndarray, actual):
    """Exact CRPS for piecewise-linear quantiles and flat extrapolated tails.

    Quantiles and actuals can be batched with probability on the last axis.
    Integrate 2 * pinball via rho_p(y-Q) = p*(y-Q) + max(Q-y, 0).
    """
    probabilities = np.asarray((0.0, *levels, 1.0))
    widths = np.diff(probabilities)
    observed = np.asarray(actual)[..., None]
    delta = (
        np.concatenate((quantiles[..., :1], quantiles, quantiles[..., -1:]), axis=-1)
        - observed
    )
    left, right = delta[..., :-1], delta[..., 1:]
    weighted = probabilities[:-1] * (left + right) / 2 + widths * (left + 2 * right) / 6
    span = right - left
    crossing = (left < 0) & (right > 0)
    fraction = np.divide(right, span, out=np.zeros_like(right), where=crossing)
    positive = np.where(
        crossing, right * fraction / 2, (np.maximum(left, 0) + np.maximum(right, 0)) / 2
    )
    return np.maximum(0.0, 2 * np.sum(widths * (positive - weighted), axis=-1))
