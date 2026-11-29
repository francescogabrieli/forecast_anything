"""Marginal quantile curves for joint path sampling.

Tail policy (declared before the Phase 7 validation run): sampling levels are
clamped to the outermost quantile levels, 0.01 and 0.99. Values beyond them are not
extrapolated, so the sampler never invents tails that the forecast does not state.
Each cell's quantile values are made non-decreasing with a running maximum.
"""

from __future__ import annotations

import numpy as np

TAIL_LOW = 0.01
TAIL_HIGH = 0.99
MEDIAN_LEVEL = 0.5


def monotone_grid(values) -> np.ndarray:
    """Return quantile values made non-decreasing along the last axis."""
    return np.maximum.accumulate(np.asarray(values, dtype=np.float64), axis=-1)


def inverse_cdf(levels, grid, uniforms) -> np.ndarray:
    """Map uniforms of shape (samples, cells) to values, one quantile grid per cell.

    `grid` has shape (cells, levels). Uniforms are clamped to [TAIL_LOW, TAIL_HIGH]
    before linear interpolation between the declared levels.
    """
    levels = np.asarray(levels, dtype=np.float64)
    grid = np.asarray(grid, dtype=np.float64)
    clipped = np.clip(np.asarray(uniforms, dtype=np.float64), TAIL_LOW, TAIL_HIGH)
    if clipped.ndim != 2 or clipped.shape[1] != grid.shape[0]:
        raise ValueError("uniforms must have shape (samples, cells)")
    values = np.empty(clipped.shape, dtype=np.float64)
    for cell in range(grid.shape[0]):
        values[:, cell] = np.interp(clipped[:, cell], levels, grid[cell])
    return values


def median_of(levels, grid) -> np.ndarray:
    """Return the median of each cell from its quantile grid."""
    levels = np.asarray(levels, dtype=np.float64)
    index = int(np.argmin(np.abs(levels - MEDIAN_LEVEL)))
    return np.asarray(grid, dtype=np.float64)[:, index]
