"""Error panels from observed history: seasonal naive references and Timestral errors.

A seasonal naive reference for lead h (1-based) uses lag = period * ceil(h / period),
read from the history observed at or before the origin. A panel is None when any
reference is not observed by the origin, so incomplete panels are never used.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta

import numpy as np


def seasonal_naive_errors(
    *,
    window_times: list[datetime],
    window_values: list[float],
    origin: datetime,
    step: timedelta,
    period: int,
    actuals,
) -> np.ndarray | None:
    """Seasonal naive errors for leads 1..H, or None when a reference is missing."""
    if period < 1 or step <= timedelta(0):
        raise ValueError("period and step must be positive")
    stamps = [origin, *window_times]
    if any(stamp.tzinfo is None or stamp.utcoffset() is None for stamp in stamps):
        raise TypeError("timezone-aware timestamps required")
    observed = dict(zip(window_times, window_values, strict=True))
    errors = []
    for lead, actual in enumerate(actuals, start=1):
        lag = period * math.ceil(lead / period)
        reference = origin + (lead - lag) * step
        if reference > origin or reference not in observed:
            return None
        errors.append(float(actual) - float(observed[reference]))
    return np.asarray(errors, dtype=np.float64)


def timestral_median_errors(actuals, median) -> np.ndarray:
    """Timestral errors (actual minus median) for the cells of one matured origin."""
    actual = np.asarray(actuals, dtype=np.float64)
    center = np.asarray(median, dtype=np.float64)
    if actual.shape != center.shape:
        raise ValueError("actuals and median must share the same cells")
    return actual - center
