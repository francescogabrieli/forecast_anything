"""Causal statistical forecast ensembles using the public provider contract."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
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
from .ensemble_weights import uniform_weights, weights_for

TIMESTRAL_APPROVALS = {
    "timestral_28m": "FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED",
    "timestral_123m": "FORECAST_ANYTHING_TIMESTRAL_123M_WEIGHTS_APPROVED",
}

STRATEGIES = ("mean", "median", "error_weighted", "stacking")
ENSEMBLE_REVISION = "statistical-ensemble-constrained-simplex-v2"
DEFAULT_MAX_TRAINING_ORIGINS = 32
_OPTION_NAMES = {
    "strategy",
    "members",
    "member_options",
    "max_training_origins",
    "weight_scope",
}


def combine_forecasts(
    forecasts: Mapping[str, ForecastResult],
    *,
    strategy: str,
    training_examples: Sequence[dict] = (),
    weight_scope: Literal["series", "global"] = "series",
    provider_id: str = "ensemble",
    provider_revision: str = ENSEMBLE_REVISION,
) -> ForecastResult:
    """Combine aligned forecasts; calibration records contain prior OOS runs only."""
    if strategy not in STRATEGIES:
        raise ValueError("unsupported ensemble strategy")
    if not isinstance(weight_scope, str) or weight_scope not in {"series", "global"}:
        raise ValueError("unsupported ensemble weight scope")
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
    learned_weights: dict[tuple[int, int], np.ndarray] = {}

    def get_weights(series_index: int, lead: int) -> np.ndarray:
        if strategy in {"mean", "median"}:
            return uniform_weights(len(names))
        cache_series = series_index if weight_scope == "series" else 0
        key = (cache_series, lead)
        if key not in learned_weights:
            weights, count, fallback = weights_for(
                strategy,
                training_examples,
                names,
                reference.series_ids,
                series_index,
                lead,
                weight_scope,
            )
            learned_weights[key] = weights
            calibration_counts.append(count)
            if fallback:
                fallbacks.add(fallback)
        return learned_weights[key]

    for series_index, _ in enumerate(reference.series_ids):
        row = []
        for lead in range(len(reference.timestamps)):
            values = np.asarray(
                [point[series_index][lead] for point in point_matrices],
                dtype=np.float64,
            )
            if strategy in {"mean", "median"}:
                value = float(values.mean() if strategy == "mean" else median(values))
            else:
                value = float(values @ get_weights(series_index, lead))
            if not isfinite(value):
                raise ValueError("ensemble produced a non-finite point")
            row.append(value)
        output.append(tuple(row))

    quantile_members = [
        index for index, member in enumerate(members) if member.quantiles is not None
    ]
    quantiles: dict[str, Matrix] | None = None
    if quantile_members:
        quantile_matrices = [members[index].quantiles for index in quantile_members]
        common_levels = set.intersection(
            *(set(matrix) for matrix in quantile_matrices if matrix is not None)
        )
        levels = sorted(common_levels, key=float)
        quantile_rows = {level: [] for level in levels}
        for series_index, _ in enumerate(reference.series_ids):
            rows = {level: [] for level in levels}
            for lead in range(len(reference.timestamps)):
                point_weights = get_weights(series_index, lead)
                q_weights = point_weights[quantile_members]
                if q_weights.sum() <= 0:
                    q_weights = uniform_weights(len(quantile_members))
                else:
                    q_weights = q_weights / q_weights.sum()
                point_values = np.asarray(
                    [
                        point_matrices[index][series_index][lead]
                        for index in quantile_members
                    ],
                    dtype=np.float64,
                )
                quantile_point = float(
                    median(point_values)
                    if strategy == "median"
                    else point_values @ q_weights
                )
                shift = output[series_index][lead] - quantile_point
                cell = []
                for level in levels:
                    values = np.asarray(
                        [
                            matrix[level][series_index][lead]
                            for matrix in quantile_matrices
                        ],
                        dtype=np.float64,
                    )
                    aggregate = (
                        median(values) if strategy == "median" else values @ q_weights
                    )
                    cell.append(float(aggregate + shift))
                cell = np.maximum.accumulate(cell)
                for level, value in zip(levels, cell, strict=True):
                    rows[level].append(value)
            for level in levels:
                quantile_rows[level].append(tuple(rows[level]))
        quantiles = {level: tuple(quantile_rows[level]) for level in levels} or None

    assumption = f"ensemble strategy={strategy}; members={','.join(names)}"
    if strategy in {"error_weighted", "stacking"}:
        assumption += (
            f"; weight_scope={weight_scope}; "
            f"calibration_origins={max(calibration_counts, default=0)}"
        )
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

    def __init__(
        self,
        members: Mapping[str, ForecastProvider],
        *,
        default_members: Sequence[str] | None = None,
    ):
        if not members:
            raise ValueError("ensemble needs at least one provider")
        self.members = dict(members)
        self.default_members = tuple(default_members or self.members)
        if not self.default_members or set(self.default_members) - self.members.keys():
            raise ValueError("ensemble defaults must identify registered members")

    def capabilities(self) -> Capabilities:
        member_capabilities = [
            member.capabilities() for member in self.members.values()
        ]
        return Capabilities(
            provider_id="ensemble",
            provider_revision=ENSEMBLE_REVISION,
            # Members are selected per request, so point is the guaranteed output.
            representations=("point",),
            supports_known_future=any(
                item.supports_known_future for item in member_capabilities
            ),
        )

    def _backtest_examples(
        self,
        request,
        names,
        member_options,
        max_origins,
        *,
        strategy="mean",
        weight_scope="series",
    ):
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
            available_at = max(
                item.available_at
                for target_rows in targets.values()
                for item in target_rows
            )
            example = {
                "origin": origin.isoformat(),
                "available_at": available_at.isoformat(),
                "series_ids": list(first.series_ids),
                "predictions": {
                    name: [list(row) for row in point_forecasts[name]] for name in names
                },
                "quantiles": {
                    name: (
                        {
                            level: [
                                list(row) for row in forecasts[name].quantiles[level]
                            ]
                            for level in forecasts[name].quantiles
                        }
                        if forecasts[name].quantiles is not None
                        else None
                    )
                    for name in names
                },
                "actual": [
                    [item.value for item in targets[series_id]]
                    for series_id in first.series_ids
                ],
                "actual_available_at": [
                    [item.available_at.isoformat() for item in targets[series_id]]
                    for series_id in first.series_ids
                ],
            }
            prior = [
                item
                for item in examples
                if datetime.fromisoformat(item["available_at"]) <= origin
            ]
            combined = combine_forecasts(
                forecasts,
                strategy=strategy,
                training_examples=prior,
                weight_scope=weight_scope,
            )
            example["combined"] = [list(row) for row in combined.point]
            example["combined_quantiles"] = (
                {
                    level: [list(row) for row in combined.quantiles[level]]
                    for level in combined.quantiles
                }
                if combined.quantiles is not None
                else None
            )
            examples.append(example)
        return examples

    def forecast(self, request: ForecastRequest) -> ForecastResult:
        request = ForecastRequest.model_validate(request.model_dump())
        unsupported = set(request.options) - _OPTION_NAMES
        if unsupported:
            raise DomainError("unsupported_options", {"options": sorted(unsupported)})
        strategy = request.options.get("strategy", "mean")
        if strategy not in STRATEGIES:
            raise DomainError("invalid_ensemble_strategy", {})
        weight_scope = request.options.get("weight_scope", "series")
        if not isinstance(weight_scope, str) or weight_scope not in {
            "series",
            "global",
        }:
            raise DomainError("invalid_ensemble_weight_scope", {})
        raw_names = request.options.get("members", list(self.default_members))
        if (
            not isinstance(raw_names, list)
            or not raw_names
            or any(not isinstance(name, str) for name in raw_names)
            or len(set(raw_names)) != len(raw_names)
            or set(raw_names) - self.members.keys()
        ):
            raise DomainError("invalid_ensemble_members", {})
        names = tuple(raw_names)
        for name in names:
            approval = TIMESTRAL_APPROVALS.get(name)
            if approval and os.environ.get(approval) != "1":
                raise DomainError(
                    "timestral_weights_not_approved",
                    {"provider_id": name, "required_environment_variable": approval},
                )
        member_options = request.options.get("member_options", {})
        if not isinstance(member_options, dict) or set(member_options) - set(names):
            raise DomainError("invalid_ensemble_member_options", {})
        if any(not isinstance(value, dict) for value in member_options.values()):
            raise DomainError("invalid_ensemble_member_options", {})
        component_forecasts = {
            name: self.members[name].forecast(
                request.model_copy(
                    update={
                        "options": member_options.get(name, {}),
                        "known_future": (
                            request.known_future
                            if self.members[name].capabilities().supports_known_future
                            else None
                        ),
                    }
                )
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
            examples = self._backtest_examples(
                request,
                names,
                member_options,
                limit,
                strategy=strategy,
                weight_scope=weight_scope,
            )
        try:
            result = combine_forecasts(
                component_forecasts,
                strategy=strategy,
                training_examples=examples,
                weight_scope=weight_scope,
            )
        except (TypeError, ValueError, KeyError, np.linalg.LinAlgError) as error:
            raise DomainError("invalid_ensemble_training_data", {}) from error
        return result.model_copy(
            update={
                "assumptions": (*request.snapshot.assumptions, result.assumptions[-1])
            }
        )
