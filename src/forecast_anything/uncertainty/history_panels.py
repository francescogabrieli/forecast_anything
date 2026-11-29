"""Seasonal naive error panels built from full observed history (Phase 7 amendment).

A panel is the vector of seasonal naive errors of one origin j over H leads:
    error[h] = value[j + h] - value[j + h - lag_h],   lag_h = period * ceil(h / period).
Panels are built at every grid step of one frequency unit, so consecutive panels
overlap. A panel is usable at time `as_of` only when every value it uses is observed
(no imputation) and every target became available at or before `as_of`. The most
recent PANEL_CAP usable panels are kept. Values after `as_of` never enter.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

PANEL_CAP = 365
_NEVER = 2**62  # exactly representable as float64, never matures


@dataclass(frozen=True)
class SeriesGrid:
    """One series on a regular grid: observed values (NaN = missing) and availability.

    `available` holds the epoch second at which each observation became usable, and
    `_NEVER` marks missing cells so that they never mature.
    """

    start: int
    step: int
    values: np.ndarray
    available: np.ndarray

    def __post_init__(self) -> None:
        if self.step <= 0 or self.values.shape != self.available.shape:
            raise ValueError("grid step must be positive and arrays must match")


def build_grids(
    series: dict[str, list[tuple[int, float | None, int]]], step: int
) -> dict[str, SeriesGrid]:
    """Put every series on one common grid from (event second, value, available second)."""
    if step <= 0:
        raise ValueError("step must be positive")
    times = [item[0] for observations in series.values() for item in observations]
    if not times:
        return {}
    start = min(times)
    end = max(times)
    if (end - start) % step:
        raise ValueError("observations must lie on the declared grid")
    length = (end - start) // step + 1
    grids = {}
    for name, observations in series.items():
        values = np.full(length, np.nan)
        available = np.full(length, _NEVER, dtype=np.int64)
        for event_second, value, available_second in observations:
            index = (event_second - start) // step
            if value is None or not math.isfinite(value):
                continue
            values[index] = float(value)
            available[index] = int(available_second)
        grids[name] = SeriesGrid(
            start=start, step=step, values=values, available=available
        )
    return grids


def _lagged(
    array: np.ndarray, horizon: int, period: int, pad: float
) -> tuple[np.ndarray, np.ndarray]:
    """Return target and reference matrices of shape (origins, horizon)."""
    length = array.shape[0]
    max_lag = period * math.ceil(horizon / period)
    padded = np.concatenate([np.full(max_lag, pad), array, np.full(horizon, pad)])
    origins = np.arange(length)
    leads = np.arange(1, horizon + 1)
    lags = period * np.ceil(leads / period).astype(np.int64)
    target = padded[origins[:, None] + max_lag + leads[None, :]]
    reference = padded[origins[:, None] + max_lag + leads[None, :] - lags[None, :]]
    return target, reference


def usable_panels(
    grids: list[SeriesGrid],
    *,
    horizon: int,
    period: int,
    as_of: int,
    cap: int = PANEL_CAP,
) -> tuple[np.ndarray, int]:
    """Return (panels, usable_count): the most recent `cap` usable panels, cells grid-major.

    Columns are ordered series by series, then lead, matching a forecast grid of shape
    (series, horizon). `usable_count` is the number of usable origins before the cap.
    """
    if not grids or horizon < 1 or period < 1:
        raise ValueError("grids, horizon and period must be positive")
    first = grids[0]
    for grid in grids:
        if (grid.start, grid.step, grid.values.shape) != (
            first.start,
            first.step,
            first.values.shape,
        ):
            raise ValueError("all series must share one grid")
    length = first.values.shape[0]
    origin_seconds = first.start + first.step * np.arange(length, dtype=np.int64)
    valid = origin_seconds <= as_of
    columns, maturity = [], np.full(length, -1, dtype=np.int64)
    for grid in grids:
        target, reference = _lagged(grid.values, horizon, period, np.nan)
        target_avail, reference_avail = _lagged(
            grid.available.astype(np.float64), horizon, period, float(_NEVER)
        )
        finite = np.isfinite(target) & np.isfinite(reference)
        valid &= finite.all(axis=1)
        valid &= (reference_avail <= origin_seconds[:, None]).all(axis=1)
        maturity = np.maximum(
            maturity,
            np.where(np.isfinite(target_avail), target_avail, _NEVER)
            .max(axis=1)
            .astype(np.int64),
        )
        columns.append(np.where(finite, target - reference, np.nan))
    valid &= maturity <= as_of
    usable = np.flatnonzero(valid)
    count = int(usable.size)
    chosen = usable[-cap:] if cap < count else usable
    if chosen.size == 0:
        return np.empty((0, horizon * len(grids))), count
    panels = np.hstack([column[chosen] for column in columns])
    return panels, count
