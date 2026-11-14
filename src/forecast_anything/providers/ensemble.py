"""Causal statistical forecast ensembles using the public provider contract."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC
from math import isfinite
from statistics import median
from typing import Literal

import numpy as np

from ..contracts import (
    Capabilities,
    DomainError,
    ForecastRequest,
    ForecastResult,
    Matrix,
)
from ..temporal import freeze
from .base import ForecastProvider, observation_grid

STRATEGIES = ("mean", "median", "error_weighted", "stacking")
ENSEMBLE_REVISION = "statistical-ensemble-v1"
DEFAULT_MAX_TRAINING_ORIGINS = 32
_OPTION_NAMES = {
    "strategy",
    "members",
    "member_options",
    "max_training_origins",
}


def _training_cells(examples, member_names, series_ids, series_index, lead):
    values = []
    actuals = []
    for example in examples:
        if tuple(example.get("series_ids", ())) != series_ids:
            continue
        predictions = example.get("predictions", {})
        actual = example.get("actual", ())
        try:
            target = float(actual[series_index][lead])
            prediction = [
                float(predictions[name][series_index][lead]) for name in member_names
            ]
        except (KeyError, IndexError, TypeError, ValueError):
            continue
        if not isfinite(target) or any(not isfinite(value) for value in prediction):
            continue
        values.append(prediction)
        actuals.append(target)
    return np.asarray(values, dtype=np.float64), np.asarray(actuals, dtype=np.float64)


def _inverse_error_weights(predictions, actuals, member_count):
    if not len(actuals):
        return np.full(member_count, 1.0 / member_count)
    errors = np.mean(np.abs(predictions - actuals[:, None]), axis=0)
    exact = np.flatnonzero(errors == 0)
    if len(exact):
        weights = np.zeros(member_count, dtype=np.float64)
        weights[exact] = 1.0 / len(exact)
        return weights
    scale = max(1.0, float(np.median(errors)))
    inverse = 1.0 / (errors + scale * 1e-12)
    return inverse / inverse.sum()


def _stacking_parameters(predictions, actuals, member_count):
    if len(actuals) < max(5, member_count + 2):
        return None
    center = predictions.mean(axis=0)
    scale = predictions.std(axis=0)
    scale[scale < 1e-12] = 1.0
    normalized = (predictions - center) / scale
    target_center = actuals.mean()
    centered_target = actuals - target_center
    regularized = normalized.T @ normalized + np.eye(member_count) * 1e-8
    coefficients = np.linalg.solve(regularized, normalized.T @ centered_target)
    weights = coefficients / scale
    intercept = float(target_center - center @ weights)
    return weights, intercept


def _weights_for(strategy, examples, member_names, series_ids, series_index, lead):
    predictions, actuals = _training_cells(
        examples, member_names, series_ids, series_index, lead
    )
    weights = _inverse_error_weights(predictions, actuals, len(member_names))
    if strategy != "stacking":
        return weights, 0.0, len(actuals), None
    fitted = _stacking_parameters(predictions, actuals, len(member_names))
    if fitted is None:
        return weights, 0.0, len(actuals), "insufficient_stacking_history"
    coefficients, intercept = fitted
    return coefficients, intercept, len(actuals), None


def combine_forecasts(
    forecasts: Mapping[str, ForecastResult],
    *,
    strategy: str,
    training_examples: Sequence[dict] = (),
    provider_id: str = "ensemble",
    provider_revision: str = ENSEMBLE_REVISION,
) -> ForecastResult:
    """Combine aligned forecasts; calibration records contain prior OOS runs only."""
    if strategy not in STRATEGIES:
        raise ValueError("unsupported ensemble strategy")
    if not forecasts:
        raise ValueError("ensemble requires at least one member")
    names = tuple(forecasts)
    members = tuple(forecasts.values())
    reference = members[0]
    point_matrices: list[Matrix] = []
    for member in members:
        if member.point is None:
            raise ValueError("ensemble members must provide point forecasts")
        point_matrices.append(member.point)
    reference_point = point_matrices[0]
    if any(
        member.series_ids != reference.series_ids
        or member.timestamps != reference.timestamps
        or member.units != reference.units
        or len(point) != len(reference_point)
        or any(len(row) != len(reference.timestamps) for row in point)
        for member, point in zip(members, point_matrices, strict=True)
    ):
        raise ValueError("ensemble members must share the same target calendar")

    output = []
    calibration_counts = []
    fallbacks = set()
    for series_index, _ in enumerate(reference.series_ids):
        row = []
        for lead in range(len(reference.timestamps)):
            values = np.asarray(
                [point[series_index][lead] for point in point_matrices],
                dtype=np.float64,
            )
            intercept = 0.0
            if strategy in {"mean", "median"}:
                value = float(values.mean() if strategy == "mean" else median(values))
            else:
                weights, intercept, count, fallback = _weights_for(
                    strategy,
                    training_examples,
                    names,
                    reference.series_ids,
                    series_index,
                    lead,
                )
                calibration_counts.append(count)
                if fallback:
                    fallbacks.add(fallback)
                value = float(values @ weights + intercept)
            if not isfinite(value):
                raise ValueError("ensemble produced a non-finite point")
            row.append(value)
        output.append(tuple(row))

    quantiles: dict[str, Matrix] | None = None
    quantile_matrices: list[dict[str, Matrix]] = []
    if strategy != "stacking":
        for member in members:
            if member.quantiles is None:
                quantile_matrices.clear()
                break
            quantile_matrices.append(member.quantiles)
    if quantile_matrices and len(quantile_matrices) == len(members):
        common_levels = set.intersection(*(set(matrix) for matrix in quantile_matrices))
        quantile_output: dict[str, Matrix] = {}
        for level in sorted(common_levels, key=float):
            matrix = []
            for series_index, _ in enumerate(reference.series_ids):
                row = []
                for lead in range(len(reference.timestamps)):
                    quantile_values = [
                        item[level][series_index][lead] for item in quantile_matrices
                    ]
                    if strategy == "mean":
                        value = float(np.mean(quantile_values))
                    elif strategy == "median":
                        value = float(median(quantile_values))
                    else:
                        weights, _, _, _ = _weights_for(
                            strategy,
                            training_examples,
                            names,
                            reference.series_ids,
                            series_index,
                            lead,
                        )
                        value = float(np.asarray(quantile_values) @ weights)
                    row.append(value)
                matrix.append(tuple(row))
            quantile_output[level] = tuple(matrix)
        quantiles = quantile_output or None

    assumption = f"ensemble strategy={strategy}; members={','.join(names)}"
    if strategy in {"error_weighted", "stacking"}:
        assumption += f"; calibration_origins={max(calibration_counts, default=0)}"
    if fallbacks:
        assumption += f"; fallback={','.join(sorted(fallbacks))}"
    return ForecastResult(
        provider_id=provider_id,
        provider_revision=provider_revision,
        series_ids=reference.series_ids,
        timestamps=reference.timestamps,
        units=reference.units,
        point=tuple(output),
        quantiles=quantiles,
        paths=None,
        sample_group_id=None,
        assumptions=(*reference.assumptions, assumption),
    )


class EnsembleProvider:
    """Configurable provider with causal rolling backtests for learned variants."""

    def __init__(self, members: Mapping[str, ForecastProvider]):
        if not members:
            raise ValueError("ensemble needs at least one provider")
        self.members = dict(members)

    def capabilities(self) -> Capabilities:
        member_capabilities = [
            member.capabilities() for member in self.members.values()
        ]
        representations: tuple[Literal["point", "marginal_quantiles"], ...] = ("point",)
        if all(
            "marginal_quantiles" in item.representations for item in member_capabilities
        ):
            representations = ("point", "marginal_quantiles")
        return Capabilities(
            provider_id="ensemble",
            provider_revision=ENSEMBLE_REVISION,
            representations=representations,
            supports_known_future=False,
        )

    def _backtest_examples(self, request, names, member_options, max_origins):
        groups, calendar = observation_grid(request.snapshot, request.frequency)
        target_groups = {name: tuple(groups[name]) for name in sorted(groups)}
        min_history = max(
            8 if "autoarima" in names else 2,
            max(
                (member_options.get(name, {}).get("period", 1) for name in names),
                default=1,
            ),
        )
        candidates = []
        for index in range(min_history - 1, len(calendar) - request.horizon):
            origin = calendar[index]
            target_times = calendar[index + 1 : index + 1 + request.horizon]
            if target_times[-1] > request.snapshot.as_of.astimezone(UTC):
                continue
            targets = {
                name: values[index + 1 : index + 1 + request.horizon]
                for name, values in target_groups.items()
            }
            if any(
                len(values) != request.horizon
                or any(
                    item.value is None
                    or item.available_at.astimezone(UTC)
                    > request.snapshot.as_of.astimezone(UTC)
                    for item in values
                )
                for values in targets.values()
            ):
                continue
            history = tuple(
                item
                for values in target_groups.values()
                for item in values[: index + 1]
                if item.event_time.astimezone(UTC) <= origin
                and item.available_at.astimezone(UTC) <= origin
            )
            candidates.append((origin, history, targets))
        examples = []
        for origin, history, targets in candidates[-max_origins:]:
            snapshot = freeze(history, origin, ("ensemble rolling-origin calibration",))
            forecasts = {}
            for name in names:
                member_request = ForecastRequest(
                    snapshot=snapshot,
                    horizon=request.horizon,
                    frequency=request.frequency,
                    known_future=None,
                    options=member_options.get(name, {}),
                )
                try:
                    forecasts[name] = self.members[name].forecast(member_request)
                except DomainError:
                    forecasts = {}
                    break
            point_forecasts: dict[str, Matrix] = {}
            for name, forecast in forecasts.items():
                if forecast.point is None:
                    point_forecasts.clear()
                    break
                point_forecasts[name] = forecast.point
            if len(point_forecasts) != len(names):
                continue
            first = forecasts[names[0]]
            if any(
                item.series_ids != first.series_ids
                or item.timestamps != first.timestamps
                for item in forecasts.values()
            ):
                continue
            examples.append(
                {
                    "origin": origin.isoformat(),
                    "series_ids": list(first.series_ids),
                    "predictions": {
                        name: [list(row) for row in point_forecasts[name]]
                        for name in names
                    },
                    "actual": [
                        [item.value for item in targets[series_id]]
                        for series_id in first.series_ids
                    ],
                }
            )
        return examples

    def forecast(self, request: ForecastRequest) -> ForecastResult:
        request = ForecastRequest.model_validate(request.model_dump())
        if request.known_future is not None:
            raise DomainError("unsupported_known_future", {})
        unsupported = set(request.options) - _OPTION_NAMES
        if unsupported:
            raise DomainError("unsupported_options", {"options": sorted(unsupported)})
        strategy = request.options.get("strategy", "mean")
        if strategy not in STRATEGIES:
            raise DomainError("invalid_ensemble_strategy", {})
        raw_names = request.options.get("members", list(self.members))
        if (
            not isinstance(raw_names, list)
            or not raw_names
            or any(not isinstance(name, str) for name in raw_names)
            or len(set(raw_names)) != len(raw_names)
            or set(raw_names) - self.members.keys()
        ):
            raise DomainError("invalid_ensemble_members", {})
        names = tuple(raw_names)
        member_options = request.options.get("member_options", {})
        if not isinstance(member_options, dict) or set(member_options) - set(names):
            raise DomainError("invalid_ensemble_member_options", {})
        if any(not isinstance(value, dict) for value in member_options.values()):
            raise DomainError("invalid_ensemble_member_options", {})
        component_forecasts = {
            name: self.members[name].forecast(
                request.model_copy(update={"options": member_options.get(name, {})})
            )
            for name in names
        }
        examples = ()
        if strategy in {"error_weighted", "stacking"}:
            limit = request.options.get(
                "max_training_origins", DEFAULT_MAX_TRAINING_ORIGINS
            )
            if type(limit) is not int or not 1 <= limit <= DEFAULT_MAX_TRAINING_ORIGINS:
                raise DomainError("invalid_ensemble_calibration_limit", {})
            examples = self._backtest_examples(request, names, member_options, limit)
        try:
            result = combine_forecasts(
                component_forecasts,
                strategy=strategy,
                training_examples=examples,
            )
        except (TypeError, ValueError, KeyError, np.linalg.LinAlgError) as error:
            raise DomainError("invalid_ensemble_training_data", {}) from error
        return result.model_copy(
            update={
                "assumptions": (*request.snapshot.assumptions, result.assumptions[-1])
            }
        )
