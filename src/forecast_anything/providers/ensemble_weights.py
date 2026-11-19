"""Deterministic constrained weight fitting for forecast ensembles."""

from collections.abc import Sequence
from itertools import combinations
from math import isfinite
from typing import Literal

import numpy as np
from numpy.typing import NDArray

WeightScope = Literal["series", "global"]


def training_cells(
    examples: Sequence[dict],
    member_names: tuple[str, ...],
    series_ids: tuple[str, ...],
    series_index: int,
    lead: int,
    weight_scope: Literal["series", "global"],
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    """Collect matched finite OOS cells for one series or the whole snapshot."""
    if weight_scope not in {"series", "global"}:
        raise ValueError("unsupported ensemble weight scope")
    selected_ids = (
        (series_ids[series_index],)
        if weight_scope == "series"
        else tuple(
            sorted(
                {
                    series_id
                    for example in examples
                    for series_id in example.get("series_ids", ())
                }
            )
        )
    )
    values: list[list[float]] = []
    actuals: list[float] = []
    for example in examples:
        example_ids = tuple(example.get("series_ids", ()))
        index_by_id = {series_id: index for index, series_id in enumerate(example_ids)}
        predictions = example.get("predictions", {})
        actual = example.get("actual", ())
        scales = example.get("series_scales", ())
        for series_id in selected_ids:
            index = index_by_id.get(series_id)
            if index is None:
                continue
            try:
                scale = float(scales[index]) if len(scales) > index else 1.0
                if not isfinite(scale) or scale <= 0:
                    continue
                target = float(actual[index][lead]) / scale
                prediction = [
                    float(predictions[name][index][lead]) / scale
                    for name in member_names
                ]
            except (KeyError, IndexError, TypeError, ValueError):
                continue
            if isfinite(target) and all(isfinite(value) for value in prediction):
                values.append(prediction)
                actuals.append(target)
    return np.asarray(values, dtype=np.float64).reshape(
        -1, len(member_names)
    ), np.asarray(actuals, dtype=np.float64)


def uniform_weights(member_count: int) -> NDArray[np.float64]:
    if type(member_count) is not int or member_count < 1:
        raise ValueError("member_count must be positive")
    return np.full(member_count, 1.0 / member_count, dtype=np.float64)


def inverse_error_weights(
    predictions: NDArray[np.float64], actuals: NDArray[np.float64]
) -> NDArray[np.float64]:
    """Shrink inverse-MAE weights toward uniform in proportion to sample size."""
    if predictions.ndim != 2 or predictions.shape[0] != len(actuals):
        raise ValueError("predictions and actuals must be aligned matrices")
    member_count = predictions.shape[1]
    equal = uniform_weights(member_count)
    count = len(actuals)
    if not count:
        return equal
    errors = np.mean(np.abs(predictions - actuals[:, None]), axis=0)
    exact = np.flatnonzero(errors == 0)
    if len(exact):
        empirical = np.zeros(member_count, dtype=np.float64)
        empirical[exact] = 1.0 / len(exact)
    else:
        scale = max(1.0, float(np.median(errors)))
        inverse = 1.0 / (errors + scale * 1e-12)
        empirical = inverse / inverse.sum()
    support = count / (count + member_count)
    return support * empirical + (1.0 - support) * equal


def _project_simplex(values: NDArray[np.float64]) -> NDArray[np.float64]:
    ordered = np.sort(values)[::-1]
    offsets = np.arange(1, len(values) + 1, dtype=np.float64)
    candidates = ordered - (np.cumsum(ordered) - 1.0) / offsets
    active = np.flatnonzero(candidates > 0)
    threshold = (np.cumsum(ordered)[active[-1]] - 1.0) / (active[-1] + 1)
    return np.maximum(values - threshold, 0.0)


STACKING_SHRINKAGE_GRID = (0.001, 0.01, 0.1, 1.0, 10.0)
MIN_WEIGHT_ORIGINS = 5
OUTLIER_K_GRID = (2.0, 3.0, 5.0, 10.0, 20.0)
_WEIGHT_CACHE: dict[tuple, tuple[NDArray[np.float64], int, str | None, float]] = {}
_OUTLIER_CACHE: dict[tuple, float | None] = {}


def _examples_signature(examples: Sequence[dict]) -> tuple | None:
    signature = []
    for index, example in enumerate(examples):
        key = example.get("weight_cache_key", example.get("origin"))
        if key is None:
            return None
        signature.append((str(key), str(example.get("split", "")), index))
    return tuple(signature)


def _usable_origins(
    examples: Sequence[dict],
    member_names: tuple[str, ...],
    series_ids: tuple[str, ...],
    series_index: int,
    lead: int,
    weight_scope: Literal["series", "global"],
) -> int:
    origins = set()
    for index, example in enumerate(examples):
        _, actuals = training_cells(
            (example,),
            member_names,
            series_ids,
            series_index,
            lead,
            weight_scope,
        )
        if len(actuals):
            origins.add(str(example.get("origin", index)))
    return len(origins)


def _primary_member_index(member_names: tuple[str, ...]) -> int | None:
    for preferred in ("timestral_28m", "timestral_123m"):
        if preferred in member_names:
            return member_names.index(preferred)
    return None


def tune_outlier_k(
    examples: Sequence[dict],
    member_names: tuple[str, ...],
) -> float | None:
    """Choose an anomaly threshold on a chronological development tail only."""
    signature = _examples_signature(examples)
    cache_key = ("outlier", member_names, signature) if signature else None
    if cache_key is not None and cache_key in _OUTLIER_CACHE:
        return _OUTLIER_CACHE[cache_key]
    eligible = [
        example for example in examples if example.get("split") in {None, "exploration"}
    ]
    origins = sorted(
        {str(row.get("origin", index)) for index, row in enumerate(eligible)}
    )
    if len(origins) < MIN_WEIGHT_ORIGINS:
        if cache_key is not None:
            _OUTLIER_CACHE[cache_key] = None
        return None
    cutoff_index = max(1, int(len(origins) * 0.75))
    validation_origins = set(origins[cutoff_index:])
    validation = [
        row
        for index, row in enumerate(eligible)
        if str(row.get("origin", index)) in validation_origins
    ]
    losses: dict[float | None, list[float]] = {None: []}
    losses.update({value: [] for value in OUTLIER_K_GRID})
    for example in validation:
        series = tuple(example.get("series_ids", ()))
        predictions = example.get("predictions", {})
        actual = example.get("actual", ())
        scales = example.get("series_scales", ())
        for series_index, _ in enumerate(series):
            for lead in range(len(actual[series_index])):
                try:
                    scale = (
                        float(scales[series_index])
                        if len(scales) > series_index
                        else 1.0
                    )
                    values = np.asarray(
                        [
                            float(predictions[name][series_index][lead])
                            for name in member_names
                        ],
                        dtype=np.float64,
                    )
                    target = float(actual[series_index][lead])
                except (KeyError, IndexError, TypeError, ValueError):
                    continue
                if not isfinite(scale) or scale <= 0 or not np.isfinite(values).all():
                    continue
                center = float(np.median(values))
                deviations = np.abs(values - center)
                for threshold in losses:
                    keep = (
                        np.ones(len(values), dtype=bool)
                        if threshold is None
                        else deviations <= threshold * scale
                    )
                    if not keep.any():
                        keep[:] = True
                    estimate = float(np.median(values[keep]))
                    losses[threshold].append(abs(target - estimate) / scale)
    means = {key: float(np.mean(value)) for key, value in losses.items() if value}
    if not means:
        if cache_key is not None:
            _OUTLIER_CACHE[cache_key] = None
        return None
    # A tie prefers no guard, then the largest K; this minimizes unnecessary
    # exclusions when the development tail shows no clear anomaly benefit.
    selected = min(
        means, key=lambda key: (means[key], float("-inf") if key is None else -key)
    )
    if cache_key is not None:
        if len(_OUTLIER_CACHE) >= 4096:
            _OUTLIER_CACHE.clear()
        _OUTLIER_CACHE[cache_key] = selected
    return selected


def tune_stacking_shrinkage(
    examples: Sequence[dict],
    member_names: tuple[str, ...],
    series_ids: tuple[str, ...],
    series_index: int,
    lead: int,
    weight_scope: Literal["series", "global"],
) -> float:
    """Choose the uniform-prior strength on a chronological development tail."""
    origins = sorted({str(row["origin"]) for row in examples if row.get("origin")})
    if len(origins) < 4:
        return 1.0
    cutoff_index = max(1, int(len(origins) * 0.75))
    cutoff = origins[cutoff_index]
    training = [row for row in examples if str(row.get("origin", "")) < cutoff]
    validation = [row for row in examples if str(row.get("origin", "")) >= cutoff]
    train_x, train_y = training_cells(
        training, member_names, series_ids, series_index, lead, weight_scope
    )
    valid_x, valid_y = training_cells(
        validation, member_names, series_ids, series_index, lead, weight_scope
    )
    if not len(train_y) or not len(valid_y):
        return 1.0
    scores = []
    for shrinkage in STACKING_SHRINKAGE_GRID:
        weights = simplex_stacking_weights(train_x, train_y, shrinkage=shrinkage)
        scores.append((float(np.mean(np.abs(valid_y - valid_x @ weights))), shrinkage))
    return min(scores, key=lambda item: (item[0], -item[1]))[1]


def simplex_stacking_weights(
    predictions: NDArray[np.float64],
    actuals: NDArray[np.float64],
    *,
    shrinkage: float,
) -> NDArray[np.float64]:
    """Fit a no-intercept convex combination with a uniform-weight ridge prior."""
    if (
        predictions.ndim != 2
        or predictions.shape[0] != len(actuals)
        or predictions.shape[1] < 1
        or not np.isfinite(predictions).all()
        or not np.isfinite(actuals).all()
        or not isfinite(shrinkage)
        or shrinkage < 0
    ):
        raise ValueError("stacking inputs must be finite, aligned, and non-negative")
    member_count = predictions.shape[1]
    equal = uniform_weights(member_count)
    if not len(actuals):
        return equal

    row_center = predictions.mean(axis=1, keepdims=True)
    design = predictions - row_center
    target = actuals - row_center[:, 0]
    scale = max(
        float(np.sqrt(np.mean(design * design))),
        float(np.sqrt(np.mean(target * target))),
        1e-12,
    )
    design, target = design / scale, target / scale
    gram = design.T @ design / len(actuals)
    rhs = design.T @ target / len(actuals)
    hessian = gram + shrinkage * np.eye(member_count)
    linear = rhs + shrinkage * equal
    best = None
    if member_count <= 12:
        # Enumerate active faces; provider ensembles here have at most five
        # members, so this exact solve is much cheaper than thousands of steps.
        for size in range(1, member_count + 1):
            for active in combinations(range(member_count), size):
                block = hessian[np.ix_(active, active)]
                kkt = np.empty((size + 1, size + 1), dtype=np.float64)
                kkt[:size, :size] = block
                kkt[:size, size] = 1.0
                kkt[size, :size] = 1.0
                kkt[size, size] = 0.0
                values = np.concatenate((linear[list(active)], np.asarray([1.0])))
                try:
                    solution = np.linalg.solve(kkt, values)[:size]
                except np.linalg.LinAlgError:
                    solution = np.linalg.lstsq(kkt, values, rcond=None)[0][:size]
                if (solution < -1e-10).any():
                    continue
                candidate = np.zeros(member_count, dtype=np.float64)
                candidate[list(active)] = np.maximum(solution, 0.0)
                candidate /= candidate.sum()
                objective = float(
                    candidate @ hessian @ candidate - 2 * linear @ candidate
                )
                if best is None or objective < best[0] - 1e-12:
                    best = objective, candidate
        return equal if best is None else best[1]

    # Keep a scalable projected-gradient path for unusually large registries.
    largest_eigenvalue = max(0.0, float(np.linalg.eigvalsh(gram)[-1]))
    lipschitz = 2.0 * (largest_eigenvalue + shrinkage)
    if lipschitz <= 0:
        return equal
    weights = equal.copy()
    momentum = weights.copy()
    acceleration = 1.0
    for _ in range(600):
        gradient = 2.0 * (gram @ momentum - rhs + shrinkage * (momentum - equal))
        updated = _project_simplex(momentum - gradient / lipschitz)
        next_acceleration = (1 + np.sqrt(1 + 4 * acceleration**2)) / 2
        momentum = updated + ((acceleration - 1) / next_acceleration) * (
            updated - weights
        )
        if np.max(np.abs(updated - weights)) < 1e-10:
            weights = updated
            break
        weights = updated
        acceleration = next_acceleration
    return weights / weights.sum()


def weights_for(
    strategy: str,
    examples: Sequence[dict],
    member_names: tuple[str, ...],
    series_ids: tuple[str, ...],
    series_index: int,
    lead: int,
    weight_scope: Literal["series", "global"] = "series",
) -> tuple[NDArray[np.float64], int, str | None, float]:
    signature = _examples_signature(examples)
    cache_key = (
        (
            strategy,
            member_names,
            series_ids,
            series_index if weight_scope == "series" else 0,
            lead,
            weight_scope,
            signature,
        )
        if signature
        else None
    )
    if cache_key is not None and cache_key in _WEIGHT_CACHE:
        weights, count, fallback, shrinkage = _WEIGHT_CACHE[cache_key]
        return weights.copy(), count, fallback, shrinkage
    predictions, actuals = training_cells(
        examples, member_names, series_ids, series_index, lead, weight_scope
    )
    origin_count = _usable_origins(
        examples, member_names, series_ids, series_index, lead, weight_scope
    )
    result: tuple[NDArray[np.float64], int, str | None, float]
    if origin_count < MIN_WEIGHT_ORIGINS:
        primary = _primary_member_index(member_names)
        if primary is None:
            result = (
                uniform_weights(len(member_names)),
                origin_count,
                "insufficient_history_median",
                0.0,
            )
        else:
            selected = np.zeros(len(member_names), dtype=np.float64)
            selected[primary] = 1.0
            result = (selected, origin_count, "insufficient_history_primary", 0.0)
    elif strategy == "stacking":
        shrinkage = tune_stacking_shrinkage(
            examples,
            member_names,
            series_ids,
            series_index,
            lead,
            weight_scope,
        )
        weights = simplex_stacking_weights(predictions, actuals, shrinkage=shrinkage)
        fallback = "insufficient_stacking_history" if not len(actuals) else None
        result = weights, origin_count, fallback, shrinkage
    else:
        shrinkage = len(actuals) / (len(actuals) + len(member_names))
        weights = inverse_error_weights(predictions, actuals)
        fallback = None
        result = weights, origin_count, fallback, shrinkage
    if cache_key is not None:
        if len(_WEIGHT_CACHE) >= 4096:
            _WEIGHT_CACHE.clear()
        weights, count, fallback, shrinkage = result
        _WEIGHT_CACHE[cache_key] = (weights.copy(), count, fallback, shrinkage)
    return result
