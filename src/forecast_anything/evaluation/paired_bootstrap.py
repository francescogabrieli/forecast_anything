"""Paired block bootstrap shared by the benchmark and the product selection rule.

Each series contributes paired losses (origin, model loss, baseline loss). Draws
pick whole series clusters and contiguous origin blocks, so overlapping multi-step
targets do not inflate the apparent sample size.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

import numpy as np

BOOTSTRAP_SAMPLES = 2000
PairedLosses = Mapping[str, Sequence[tuple[str, float, float]]]


def panel_improvement(series_samples):
    """Return baseline-minus-model loss and relative skill over series with pairs."""
    if not series_samples:
        return None, None
    model_mean = float(
        np.mean(
            [
                np.mean([item[1] for item in sample])
                for sample in series_samples
                if sample
            ]
        )
    )
    baseline_mean = float(
        np.mean(
            [
                np.mean([item[2] for item in sample])
                for sample in series_samples
                if sample
            ]
        )
    )
    return baseline_mean - model_mean, (
        1.0 - model_mean / baseline_mean if baseline_mean else None
    )


def _window_sums(values, width):
    extended = np.concatenate((values, values[:, : width - 1]), axis=1)
    cumulative = np.concatenate(
        (np.zeros((len(values), 1)), np.cumsum(extended, axis=1)), axis=1
    )
    return cumulative[:, width:] - cumulative[:, :-width]


def _equal_length_draws(paired, series, block_size, rng, samples):
    origin_count = len(paired[series[0]])
    model_values = np.asarray(
        [[item[1] for item in paired[series_id]] for series_id in series],
        dtype=np.float64,
    )
    baseline_values = np.asarray(
        [[item[2] for item in paired[series_id]] for series_id in series],
        dtype=np.float64,
    )
    full_blocks, remainder = divmod(origin_count, block_size)
    full_count = max(1, full_blocks)
    model_full = _window_sums(model_values, block_size)
    baseline_full = _window_sums(baseline_values, block_size)
    chosen_series = rng.integers(0, len(series), size=(samples, len(series)))
    starts = rng.integers(
        0,
        origin_count,
        size=(samples, len(series), full_count + int(bool(remainder))),
    )
    if full_blocks:
        model_totals = np.take_along_axis(
            model_full[chosen_series], starts[:, :, :full_blocks], axis=2
        ).sum(axis=2)
        baseline_totals = np.take_along_axis(
            baseline_full[chosen_series], starts[:, :, :full_blocks], axis=2
        ).sum(axis=2)
    else:
        model_totals = np.zeros((samples, len(series)), dtype=np.float64)
        baseline_totals = np.zeros_like(model_totals)
    if remainder:
        model_totals += np.take_along_axis(
            _window_sums(model_values, remainder)[chosen_series],
            starts[:, :, full_blocks : full_blocks + 1],
            axis=2,
        )[:, :, 0]
        baseline_totals += np.take_along_axis(
            _window_sums(baseline_values, remainder)[chosen_series],
            starts[:, :, full_blocks : full_blocks + 1],
            axis=2,
        )[:, :, 0]
    model_means = (model_totals / origin_count).mean(axis=1)
    baseline_means = (baseline_totals / origin_count).mean(axis=1)
    draws = (baseline_means - model_means).tolist()
    relative = np.divide(
        baseline_means - model_means,
        baseline_means,
        out=np.full_like(baseline_means, np.nan),
        where=baseline_means != 0,
    ).tolist()
    return draws, [value for value in relative if math.isfinite(value)]


def _ragged_draws(paired, series, block_size, rng, samples):
    # Missing origins can make series panels ragged; keep the same block scheme.
    draws, relative_draws = [], []
    for _ in range(samples):
        chosen_series = [series[rng.integers(len(series))] for _ in series]
        sample = []
        for series_id in chosen_series:
            pairs = paired[series_id]
            indices: list[int] = []
            while len(indices) < len(pairs):
                start = int(rng.integers(len(pairs)))
                indices.extend(
                    (start + offset) % len(pairs) for offset in range(block_size)
                )
            sample.append([pairs[index] for index in indices[: len(pairs)]])
        improvement, relative = panel_improvement(sample)
        if improvement is not None:
            draws.append(improvement)
        if relative is not None:
            relative_draws.append(relative)
    return draws, relative_draws


def _interval(values):
    if not values:
        return None, None
    lower, upper = np.quantile(values, (0.025, 0.975)).tolist()
    return lower, upper


def block_bootstrap(
    paired: PairedLosses,
    *,
    horizon: int,
    stride: int,
    seed: int,
    samples: int = BOOTSTRAP_SAMPLES,
) -> dict:
    """Bootstrap the paired improvement of model over baseline with fixed seed."""
    series = sorted(paired)
    count = sum(len(values) for values in paired.values())
    estimate, estimate_relative = panel_improvement(
        [paired[series_id] for series_id in series]
    )
    if not series:
        return {"estimate": None, "lower": None, "upper": None, "count": 0}
    block_size = max(1, math.ceil(horizon / stride))
    rng = np.random.default_rng(seed)
    if len({len(paired[series_id]) for series_id in series}) == 1:
        draws, relative_draws = _equal_length_draws(
            paired, series, block_size, rng, samples
        )
    else:
        draws, relative_draws = _ragged_draws(paired, series, block_size, rng, samples)
    lower, upper = _interval(draws)
    relative_lower, relative_upper = _interval(relative_draws)
    return {
        "estimate": estimate,
        "relative_skill": estimate_relative,
        "relative_skill_lower": relative_lower,
        "relative_skill_upper": relative_upper,
        "lower": lower,
        "upper": upper,
        "count": count,
        "series_count": len(series),
        "block_size": block_size,
        "samples": samples,
    }
