"""Two-member 28M/123M ensemble with weights learned only from development origins.

The method is chosen on a chronological tail of the development origins with the
production combiner. Fewer than five development origins give a simple average.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from math import isfinite

import numpy as np

from ..contracts import ForecastResult
from .ensemble_combine import combine_forecasts

PAIR_MEMBERS = ("timestral_28m", "timestral_123m")
PAIR_PROVIDER_ID = "ensemble_timestral_pair"
PAIR_REVISION = "ensemble-timestral-pair-dev-v1"
MIN_PAIR_ORIGINS = 5
# A 75/25 chronological tail leaves at least MIN_PAIR_ORIGINS for training.
PAIR_TAIL_MIN_ORIGINS = 7
_TAIL_METHODS = ("error_weighted", "stacking")


def _origin(example: dict) -> datetime:
    return datetime.fromisoformat(example["origin"]).astimezone(UTC)


def _point_result(
    example: dict, name: str, timestamps: tuple[datetime, ...]
) -> ForecastResult:
    series_ids = tuple(example["series_ids"])
    return ForecastResult(
        provider_id=name,
        provider_revision=PAIR_REVISION,
        series_ids=series_ids,
        timestamps=timestamps,
        units=("value",) * len(series_ids),
        point=tuple(
            tuple(float(value) for value in row) for row in example["predictions"][name]
        ),
        quantiles=None,
        paths=None,
        sample_group_id=None,
        assumptions=(),
    )


def _timestamps(example: dict) -> tuple[datetime, ...]:
    origin = _origin(example)
    return tuple(
        origin + timedelta(days=index + 1) for index in range(len(example["actual"][0]))
    )


def _combined(example: dict, training: Sequence[dict], strategy: str) -> ForecastResult:
    timestamps = _timestamps(example)
    forecasts = {
        name: _point_result(example, name, timestamps) for name in PAIR_MEMBERS
    }
    return combine_forecasts(
        forecasts,
        strategy=strategy,
        training_examples=training,
        weight_scope="global",
        series_scales=example["series_scales"],
        provider_id=PAIR_PROVIDER_ID,
        provider_revision=PAIR_REVISION,
    )


def _validation_mae(
    strategy: str, training: Sequence[dict], validation: Sequence[dict]
) -> float:
    losses = []
    for example in validation:
        combined = _combined(example, training, strategy)
        for series_index, actual_row in enumerate(example["actual"]):
            scale = float(example["series_scales"][series_index])
            if not isfinite(scale) or scale <= 0:
                continue
            for lead, actual in enumerate(actual_row):
                losses.append(
                    abs(float(actual) - combined.point[series_index][lead]) / scale
                )
    return float(np.mean(losses)) if losses else float("inf")


def pair_strategy(training_examples: Sequence[dict]) -> str:
    """Return mean, error_weighted or stacking from development origins only."""
    ordered = sorted(training_examples, key=_origin)
    origins = sorted({_origin(example) for example in ordered})
    if len(origins) < MIN_PAIR_ORIGINS:
        return "mean"
    if len(origins) < PAIR_TAIL_MIN_ORIGINS:
        return "error_weighted"
    cutoff = origins[max(1, int(len(origins) * 0.75))]
    training = [example for example in ordered if _origin(example) < cutoff]
    validation = [example for example in ordered if _origin(example) >= cutoff]
    losses = {
        method: _validation_mae(method, training, validation)
        for method in _TAIL_METHODS
    }
    # A tie keeps the simpler inverse-error weights.
    return (
        "stacking"
        if losses["stacking"] < losses["error_weighted"]
        else ("error_weighted")
    )


def pair_forecast(
    forecasts: Mapping[str, ForecastResult],
    training_examples: Sequence[dict],
    series_scales: Sequence[float],
) -> tuple[ForecastResult, str]:
    """Combine 28M and 123M forecasts with the development-chosen weights."""
    if set(forecasts) != set(PAIR_MEMBERS):
        raise ValueError("pair ensemble requires exactly the 28M and 123M members")
    strategy = pair_strategy(training_examples)
    result = combine_forecasts(
        forecasts,
        strategy=strategy,
        training_examples=training_examples,
        weight_scope="global",
        series_scales=series_scales,
        provider_id=PAIR_PROVIDER_ID,
        provider_revision=PAIR_REVISION,
    )
    return (
        result.model_copy(
            update={
                "assumptions": (
                    *result.assumptions,
                    f"pair_method={strategy}; development_origins="
                    f"{len({_origin(example) for example in training_examples})}",
                )
            }
        ),
        strategy,
    )
