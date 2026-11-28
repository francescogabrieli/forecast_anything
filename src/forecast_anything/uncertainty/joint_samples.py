"""Joint sample generation for the three declared candidates.

C1: Schaake reordering with Timestral error panels of matured origins.
C2: Gaussian copula with a rank correlation estimated from seasonal naive panels.
C3: Schaake reordering with the same seasonal naive panels as C2.

Below MIN_PANELS matured panels the sampler raises `insufficient_joint_support`.
It never falls back to independence silently.
"""

from __future__ import annotations

import hashlib

import numpy as np

from ..contracts import DomainError
from .joint_dependence import (
    canonical_panels,
    gaussian_copula_uniforms,
    repaired_correlation,
    schaake_uniforms,
    spearman_correlation,
)
from .joint_marginals import inverse_cdf, monotone_grid

MIN_PANELS = 20
DEFAULT_SAMPLES = 1000
MAX_SAMPLES = 10000
CANDIDATES = {
    "C1": "timestral_error_schaake",
    "C2": "seasonal_naive_gaussian_copula",
    "C3": "seasonal_naive_schaake",
}


def make_rng(seed: int, *parts: int) -> np.random.Generator:
    """Deterministic generator from a fixed seed and integer identifiers."""
    if type(seed) is not int or any(type(part) is not int for part in parts):
        raise DomainError(
            "invalid_sampling_request", {"reason": "integer seed required"}
        )
    return np.random.default_rng([seed, *parts])


def support_digest(panels) -> str:
    """Digest of the canonical panel support, independent of input order."""
    ordered = canonical_panels(panels)
    header = f"{ordered.shape[0]}x{ordered.shape[1]}".encode()
    return hashlib.sha256(header + np.ascontiguousarray(ordered).tobytes()).hexdigest()


def sample_cells(
    grid, levels, candidate: str, *, samples: int, rng, panels
) -> np.ndarray:
    """Return sampled cell values of shape (samples, cells) for one candidate."""
    if candidate not in CANDIDATES:
        raise DomainError("invalid_joint_method", {"candidate": candidate})
    if type(samples) is not int or not 0 < samples <= MAX_SAMPLES:
        raise DomainError(
            "invalid_sampling_request",
            {"reason": "samples must be in (0, MAX_SAMPLES]"},
        )
    count = 0 if panels is None else int(np.asarray(panels).shape[0])
    if count < MIN_PANELS:
        raise DomainError(
            "insufficient_joint_support",
            {
                "available_panels": count,
                "required_panels": MIN_PANELS,
                "method": CANDIDATES[candidate],
            },
        )
    ordered = canonical_panels(panels)
    grid = monotone_grid(grid)
    if ordered.shape[1] != grid.shape[0]:
        raise DomainError(
            "invalid_joint_support",
            {
                "panel_cells": int(ordered.shape[1]),
                "forecast_cells": int(grid.shape[0]),
            },
        )
    if candidate == "C2":
        corr = repaired_correlation(spearman_correlation(ordered))
        uniforms = gaussian_copula_uniforms(corr, samples, rng)
    else:
        uniforms = schaake_uniforms(ordered, samples, rng)
    return inverse_cdf(levels, grid, uniforms)
