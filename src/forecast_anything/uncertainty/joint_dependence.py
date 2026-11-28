"""Dependence structures for joint path sampling: rank panels, Schaake, Gaussian copula.

Panels are arrays of shape (panels, cells): one historical error vector per matured
origin. Rows are sorted canonically before use, so the input order does not matter.
"""

from __future__ import annotations

import math

import numpy as np

SHRINKAGE = 0.5
EIGEN_FLOOR = 1e-6


def canonical_panels(panels) -> np.ndarray:
    """Return panel rows in a canonical lexicographic order."""
    panels = np.asarray(panels, dtype=np.float64)
    if panels.ndim != 2 or panels.shape[0] == 0:
        raise ValueError("panels must be a non-empty (panels, cells) matrix")
    order = np.lexsort(panels.T[::-1])
    return panels[order]


def panel_ranks(panels) -> np.ndarray:
    """Ranks 1..K of every cell across the K panels (stable for ties)."""
    panels = np.asarray(panels, dtype=np.float64)
    count, cells = panels.shape
    order = np.argsort(panels, axis=0, kind="stable")
    ranks = np.empty((count, cells), dtype=np.int64)
    positions = np.arange(1, count + 1, dtype=np.int64)
    for cell in range(cells):
        ranks[order[:, cell], cell] = positions
    return ranks


def spearman_correlation(panels) -> np.ndarray:
    """Rank correlation between cells, estimated over panels; constant cells get 0."""
    ranks = panel_ranks(panels).astype(np.float64)
    centered = ranks - ranks.mean(axis=0)
    scale = np.sqrt((centered**2).sum(axis=0))
    normalized = np.zeros_like(centered)
    usable = scale > 0
    normalized[:, usable] = centered[:, usable] / scale[usable]
    corr = normalized.T @ normalized
    np.fill_diagonal(corr, 1.0)
    return corr


def repaired_correlation(corr) -> np.ndarray:
    """Shrink toward identity by SHRINKAGE, then clip eigenvalues to a positive floor."""
    corr = np.asarray(corr, dtype=np.float64)
    cells = corr.shape[0]
    shrunk = (1.0 - SHRINKAGE) * corr + SHRINKAGE * np.eye(cells)
    values, vectors = np.linalg.eigh(shrunk)
    values = np.maximum(values, EIGEN_FLOOR)
    repaired = (vectors * values) @ vectors.T
    scale = np.sqrt(np.diag(repaired))
    return repaired / np.outer(scale, scale)


def normal_cdf(values) -> np.ndarray:
    """Standard normal CDF, elementwise."""
    scaled = np.asarray(values, dtype=np.float64) / math.sqrt(2.0)
    return 0.5 * (1.0 + np.vectorize(math.erf)(scaled))


def gaussian_copula_uniforms(corr, samples: int, rng) -> np.ndarray:
    """Uniforms from a Gaussian copula with the repaired correlation matrix."""
    values, vectors = np.linalg.eigh(np.asarray(corr, dtype=np.float64))
    factor = vectors * np.sqrt(np.maximum(values, 0.0))
    noise = rng.standard_normal((samples, corr.shape[0]))
    return normal_cdf(noise @ factor.T)


def schaake_uniforms(panels, samples: int, rng) -> np.ndarray:
    """Schaake reordering: sample i follows panel i mod K through its cell ranks.

    Cell d of sample i lies in the rank stratum of its panel, with uniform jitter
    inside the stratum. Marginals stay uniform; the joint ranks follow the panels.
    """
    ranks = panel_ranks(panels)
    count, cells = ranks.shape
    template = np.arange(samples) % count
    jitter = rng.random((samples, cells))
    return (ranks[template, :] - 1 + jitter) / count


def independent_uniforms(samples: int, cells: int, rng) -> np.ndarray:
    """Independent uniforms for every cell."""
    return rng.random((samples, cells))


def comonotone_uniforms(samples: int, cells: int) -> np.ndarray:
    """The same stratified level for every cell of a sample (full comonotonicity)."""
    levels = (np.arange(samples, dtype=np.float64) + 0.5) / samples
    return np.repeat(levels[:, None], cells, axis=1)
