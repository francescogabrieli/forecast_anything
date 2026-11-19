"""Multi-series scores and paired panel inference for Phase 1b."""

from __future__ import annotations

import math
from collections import defaultdict
from statistics import fmean

import numpy as np

from forecast_anything.contracts import ForecastResult
from forecast_anything.evaluation.conformal import quantile_crps
from forecast_anything.evaluation.metrics import forecast_metrics

from .scoring import diebold_mariano, score_origin

INTERVALS = {0.5: (0.25, 0.75), 0.8: (0.1, 0.9), 0.9: (0.05, 0.95)}


def _quantile_matrix(forecast: ForecastResult):
    if not forecast.quantiles:
        return None
    levels = tuple(sorted(float(level) for level in forecast.quantiles))
    source = {float(level): matrix for level, matrix in forecast.quantiles.items()}
    values = np.asarray([source[level] for level in levels], dtype=np.float64)
    return levels, np.moveaxis(values, 0, -1)


def _quantile_at(levels, values, requested):
    upper = int(np.searchsorted(levels, requested, side="right"))
    if upper == 0:
        return values[..., 0]
    if upper == len(levels):
        return values[..., -1]
    low = upper - 1
    weight = (requested - levels[low]) / (levels[upper] - levels[low])
    return values[..., low] * (1 - weight) + values[..., upper] * weight


def score_window(
    forecast: ForecastResult,
    actual: tuple[tuple[float, ...], ...],
    history: tuple[tuple[float, ...], ...],
    period: int,
    history_scales: tuple[float | None, ...] | None = None,
) -> dict:
    core = forecast_metrics(forecast, actual)
    scale_free = score_origin(
        forecast,
        actual=actual,
        history=history,
        period=period,
        core_metrics=core,
    )
    score = {
        **scale_free,
        "mae": core["mae"],
        "pinball": core["pinball"],
        "coverage": {},
        "crps": None,
    }
    if history_scales is not None and forecast.point is not None:
        if len(history_scales) != len(actual):
            raise ValueError("seasonal scales must align with forecast series")
        scaled = []
        for observed, predicted, scale in zip(
            actual, forecast.point, history_scales, strict=True
        ):
            if scale is None or scale == 0:
                scaled = []
                score["mase"] = None
                score["mase_reason"] = "zero_or_missing_seasonal_scale"
                break
            scaled.extend(
                abs(target - point) / scale
                for target, point in zip(observed, predicted, strict=True)
            )
        if scaled:
            score["mase"] = fmean(scaled)
            score["mase_reason"] = None
    quantiles = _quantile_matrix(forecast)
    if quantiles is None:
        return score
    levels, values = quantiles
    observed = np.asarray(actual, dtype=np.float64)
    score["crps"] = float(np.mean(quantile_crps(levels, values, observed)))
    for nominal, (low, high) in INTERVALS.items():
        lower = _quantile_at(levels, values, low)
        upper = _quantile_at(levels, values, high)
        score["coverage"][str(nominal)] = float(
            np.mean((lower <= observed) & (observed <= upper))
        )
    return score


def _paired_rows(rows, model, baseline, metric):
    by_series = defaultdict(dict)
    for row in rows:
        if row["provider"] not in {model, baseline} or row["split"] != "selection":
            continue
        value = row["scores"].get(metric)
        if value is None:
            continue
        by_series[row["series_id"]].setdefault(row["origin"], {})[row["provider"]] = (
            float(value)
        )
    paired = {}
    for series_id, origins in by_series.items():
        pairs = [
            (origin, values[model], values[baseline])
            for origin, values in sorted(origins.items())
            if {model, baseline} <= values.keys()
        ]
        if pairs:
            paired[series_id] = pairs
    return paired


def _panel_improvement(series_samples, model, baseline):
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


def panel_bootstrap(
    rows,
    model,
    baseline,
    metric,
    *,
    horizon,
    stride,
    seed,
    samples=2000,
):
    """Paired bootstrap over series clusters and contiguous origin blocks."""
    paired = _paired_rows(rows, model, baseline, metric)
    series = sorted(paired)
    flattened = [pair for values in paired.values() for pair in values]
    estimate, estimate_relative = _panel_improvement(
        [paired[series_id] for series_id in series], model, baseline
    )
    if not series:
        return {"estimate": None, "lower": None, "upper": None, "count": 0}
    block_size = max(1, math.ceil(horizon / stride))
    rng = np.random.default_rng(seed)
    draws = []
    relative_draws = []
    lengths = {len(paired[series_id]) for series_id in series}
    if len(lengths) == 1:
        origin_count = lengths.pop()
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

        def window_sums(values, width):
            extended = np.concatenate((values, values[:, : width - 1]), axis=1)
            cumulative = np.concatenate(
                (np.zeros((len(values), 1)), np.cumsum(extended, axis=1)), axis=1
            )
            return cumulative[:, width:] - cumulative[:, :-width]

        model_full = window_sums(model_values, block_size)
        baseline_full = window_sums(baseline_values, block_size)
        model_partial = window_sums(model_values, remainder) if remainder else None
        baseline_partial = (
            window_sums(baseline_values, remainder) if remainder else None
        )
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
                model_partial[chosen_series],
                starts[:, :, full_blocks : full_blocks + 1],
                axis=2,
            )[:, :, 0]
            baseline_totals += np.take_along_axis(
                baseline_partial[chosen_series],
                starts[:, :, full_blocks : full_blocks + 1],
                axis=2,
            )[:, :, 0]
        sampled_model = model_totals / origin_count
        sampled_baseline = baseline_totals / origin_count
        model_means = sampled_model.mean(axis=1)
        baseline_means = sampled_baseline.mean(axis=1)
        draws = (baseline_means - model_means).tolist()
        relative_draws = np.divide(
            baseline_means - model_means,
            baseline_means,
            out=np.full_like(baseline_means, np.nan),
            where=baseline_means != 0,
        ).tolist()
        relative_draws = [value for value in relative_draws if math.isfinite(value)]
    else:
        # Missing origins can make series panels ragged; retain the same
        # contiguous-block scheme for this less common case.
        for _ in range(samples):
            chosen_series = [series[rng.integers(len(series))] for _ in series]
            sample = []
            for series_id in chosen_series:
                pairs = paired[series_id]
                indices = []
                while len(indices) < len(pairs):
                    start = int(rng.integers(len(pairs)))
                    indices.extend(
                        (start + offset) % len(pairs) for offset in range(block_size)
                    )
                sample.append([pairs[index] for index in indices[: len(pairs)]])
            improvement, relative = _panel_improvement(sample, model, baseline)
            if improvement is not None:
                draws.append(improvement)
            if relative is not None:
                relative_draws.append(relative)
    if not draws:
        lower = upper = None
    else:
        lower, upper = np.quantile(draws, (0.025, 0.975)).tolist()
    if relative_draws:
        relative_lower, relative_upper = np.quantile(
            relative_draws, (0.025, 0.975)
        ).tolist()
    else:
        relative_lower = relative_upper = None
    return {
        "estimate": estimate,
        "relative_skill": estimate_relative,
        "relative_skill_lower": relative_lower,
        "relative_skill_upper": relative_upper,
        "lower": lower,
        "upper": upper,
        "count": len(flattened),
        "series_count": len(series),
        "block_size": block_size,
        "samples": samples,
    }


def aggregate_origin_losses(rows, model, baseline, metric):
    """Average matched series losses at each forecast origin timestamp."""
    paired = _paired_rows(rows, model, baseline, metric)
    by_origin = defaultdict(lambda: [[], []])
    for pairs in paired.values():
        for origin, model_loss, baseline_loss in pairs:
            by_origin[origin][0].append(model_loss)
            by_origin[origin][1].append(baseline_loss)
    origins = sorted(by_origin)
    return (
        [fmean(by_origin[origin][0]) for origin in origins],
        [fmean(by_origin[origin][1]) for origin in origins],
    )


def panel_diebold_mariano(rows, model, baseline, metric, *, horizon, stride):
    model_losses, baseline_losses = aggregate_origin_losses(
        rows, model, baseline, metric
    )
    return diebold_mariano(
        model_losses,
        baseline_losses,
        horizon=horizon,
        stride=stride,
    )


def holm_adjust(p_values):
    ordered = sorted(
        ((index, value) for index, value in enumerate(p_values) if value is not None),
        key=lambda pair: (pair[1], pair[0]),
    )
    adjusted = [None] * len(p_values)
    running = 0.0
    for rank, (index, value) in enumerate(ordered):
        running = max(running, min(1.0, (len(ordered) - rank) * value))
        adjusted[index] = running
    return adjusted


def summarize(rows):
    """Average each series first, then average series within its domain."""
    values = defaultdict(lambda: defaultdict(list))
    for row in rows:
        if row["split"] != "selection":
            continue
        group = (row["domain"], row["horizon"], row["provider"])
        values[group][row["series_id"]].append(row["scores"])
    result = {}
    for group, per_series in values.items():
        metrics = defaultdict(list)
        for series_scores in per_series.values():
            for key in ("mae", "mase", "smape", "wql", "crps"):
                available = [
                    score[key] for score in series_scores if score.get(key) is not None
                ]
                if available:
                    metrics[key].append(fmean(available))
            for level in ("0.5", "0.8", "0.9"):
                available = [
                    score["coverage"][level]
                    for score in series_scores
                    if level in score.get("coverage", {})
                ]
                if available:
                    metrics[f"coverage_{level}"].append(fmean(available))
            labels = sorted(
                {
                    label
                    for score in series_scores
                    for label in score.get("pinball", {})
                },
                key=float,
            )
            for label in labels:
                available = [
                    score["pinball"][label]
                    for score in series_scores
                    if label in score.get("pinball", {})
                ]
                if available:
                    metrics[f"pinball_{label}"].append(fmean(available))
        result[group] = {
            "series_count": len(per_series),
            "origin_count": sum(len(items) for items in per_series.values()),
            **{key: fmean(items) for key, items in metrics.items()},
        }
    return result
