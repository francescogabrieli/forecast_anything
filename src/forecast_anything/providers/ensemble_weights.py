"""Deterministic constrained weight fitting for forecast ensembles."""

from collections.abc import Sequence
from math import isfinite
from typing import Literal

import numpy as np
from numpy.typing import NDArray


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
        (series_ids[series_index],) if weight_scope == "series" else series_ids
    )
    values: list[list[float]] = []
    actuals: list[float] = []
    for example in examples:
        example_ids = tuple(example.get("series_ids", ()))
        index_by_id = {series_id: index for index, series_id in enumerate(example_ids)}
        predictions = example.get("predictions", {})
        actual = example.get("actual", ())
        for series_id in selected_ids:
            index = index_by_id.get(series_id)
            if index is None:
                continue
            try:
                target = float(actual[index][lead])
                prediction = [
                    float(predictions[name][index][lead]) for name in member_names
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
    largest_eigenvalue = max(0.0, float(np.linalg.eigvalsh(gram)[-1]))
    lipschitz = 2.0 * (largest_eigenvalue + shrinkage)
    if lipschitz <= 0:
        return equal

    weights = equal.copy()
    for _ in range(5000):
        gradient = 2.0 * (gram @ weights - rhs + shrinkage * (weights - equal))
        updated = _project_simplex(weights - gradient / lipschitz)
        if np.max(np.abs(updated - weights)) < 1e-12:
            weights = updated
            break
        weights = updated
    return weights / weights.sum()


def weights_for(
    strategy: str,
    examples: Sequence[dict],
    member_names: tuple[str, ...],
    series_ids: tuple[str, ...],
    series_index: int,
    lead: int,
    weight_scope: Literal["series", "global"] = "series",
) -> tuple[NDArray[np.float64], int, str | None]:
    predictions, actuals = training_cells(
        examples, member_names, series_ids, series_index, lead, weight_scope
    )
    if strategy == "stacking":
        shrinkage = len(member_names) / max(1, len(actuals))
        weights = simplex_stacking_weights(predictions, actuals, shrinkage=shrinkage)
        fallback = "insufficient_stacking_history" if not len(actuals) else None
    else:
        weights = inverse_error_weights(predictions, actuals)
        fallback = None
    return weights, len(actuals), fallback
