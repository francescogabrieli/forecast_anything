"""Development rows, scaled errors and calibration histories for pipeline candidates."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from statistics import fmean

import numpy as np

from ..contracts import ForecastRequest, ForecastResult
from ..evaluation.conformal import CalibrationCell
from ..providers.base import frequency_step
from .ensemble_combine import combine_forecasts, quantile_lists, require_point
from .ensemble_pair import PAIR_MEMBERS, pair_forecast
from .ensemble_weights import WeightScope
from .pipeline_backtest import _quantile_cell, _series_scales, development_split_index
from .pipeline_options import PipelineOptions

DevRow = dict
ForecastOf = Callable[[DevRow], ForecastResult]


def _utc(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)


def example_origin(example: dict) -> datetime:
    return _utc(example["origin"])


def example_available_at(example: dict) -> datetime:
    return _utc(example["available_at"])


def example_forecast(
    example: dict,
    name: str,
    timestamps: tuple[datetime, ...],
    units: tuple[str, ...],
) -> ForecastResult:
    """Rebuild one member's causal development forecast from a backtest example."""
    source = example.get("quantiles", {}).get(name)
    return ForecastResult(
        provider_id=name,
        provider_revision="pipeline-development",
        series_ids=tuple(example["series_ids"]),
        timestamps=timestamps,
        units=units,
        point=tuple(
            tuple(float(value) for value in row) for row in example["predictions"][name]
        ),
        quantiles=(
            None
            if not source
            else {
                level: tuple(tuple(float(value) for value in row) for row in matrix)
                for level, matrix in source.items()
            }
        ),
        paths=None,
        sample_group_id=None,
        assumptions=(),
    )


def development_skeleton(
    request: ForecastRequest,
    examples: Sequence[dict],
    options: PipelineOptions,
) -> list[DevRow]:
    """Chronological mature origins with split, scales and target timestamps."""
    step = frequency_step(request.frequency)
    ordered = sorted(examples, key=lambda item: item["origin"])
    split_index = development_split_index(len(ordered))
    rows = []
    for index, example in enumerate(ordered):
        origin = example_origin(example)
        series_ids = tuple(example["series_ids"])
        scales = _series_scales(request, series_ids, origin, options)
        horizon = len(example["actual"][0])
        rows.append(
            {
                "split": "exploration" if index < split_index else "selection",
                "origin": origin,
                "example": example,
                "scales": tuple(scales[series_id] for series_id in series_ids),
                "timestamps": tuple(origin + step * (k + 1) for k in range(horizon)),
            }
        )
    return rows


def member_rows(
    skeleton: Sequence[DevRow], name: str, units: tuple[str, ...]
) -> list[DevRow]:
    """Development rows for a single member; corrected equals base."""
    rows = []
    for row in skeleton:
        forecast = example_forecast(row["example"], name, row["timestamps"], units)
        rows.append({**row, "base": forecast, "corrected": forecast})
    return rows


def pair_rows(
    skeleton: Sequence[DevRow],
    units: tuple[str, ...],
) -> list[DevRow]:
    """Causal 28M/123M ensemble rows; weights use only exploration origins before each row."""
    exploration = [row["example"] for row in skeleton if row["split"] == "exploration"]
    rows = []
    for row in skeleton:
        origin = row["origin"]
        prior = [
            example
            for example in exploration
            if example_origin(example) < origin
            and example_available_at(example) <= origin
        ]
        forecasts = {
            name: example_forecast(row["example"], name, row["timestamps"], units)
            for name in PAIR_MEMBERS
        }
        forecast, _ = pair_forecast(forecasts, prior, row["scales"])
        rows.append({**row, "base": forecast, "corrected": forecast})
    return rows


def recombined_examples(
    request: ForecastRequest,
    examples: Sequence[dict],
    names: tuple[str, ...],
    *,
    strategy: str,
    weight_scope: WeightScope,
) -> list[dict]:
    """Recompute causal combined outputs for a subset of backtest members."""
    step = frequency_step(request.frequency)
    ordered = sorted(examples, key=lambda item: item["origin"])
    result = []
    for example in ordered:
        origin = example_origin(example)
        prior = [
            item
            for item in ordered
            if example_origin(item) < origin and example_available_at(item) <= origin
        ]
        horizon = len(example["actual"][0])
        timestamps = tuple(origin + step * (k + 1) for k in range(horizon))
        units = ("value",) * len(example["series_ids"])
        forecasts = {
            name: example_forecast(example, name, timestamps, units) for name in names
        }
        combined = combine_forecasts(
            forecasts,
            strategy=strategy,
            training_examples=prior,
            weight_scope=weight_scope,
            series_scales=example["series_scales"],
        )
        result.append(
            {
                **example,
                "combined": [list(row) for row in require_point(combined)],
                "combined_quantiles": quantile_lists(combined.quantiles),
            }
        )
    return result


def scaled_losses(
    rows: Sequence[DevRow], forecast_of: ForecastOf, boundary: datetime
) -> dict[tuple[str, str], float]:
    """Mean seasonal-scaled absolute error per (series, origin), targets up to the boundary."""
    losses: dict[tuple[str, str], float] = {}
    for row in rows:
        forecast = forecast_of(row)
        if forecast.point is None:
            raise ValueError("development forecast has no point values")
        point = forecast.point
        origin_key = row["origin"].isoformat()
        for series_index, actual_row in enumerate(row["example"]["actual"]):
            scale = float(row["scales"][series_index])
            errors = [
                abs(float(actual) - float(point[series_index][lead])) / scale
                for lead, actual in enumerate(actual_row)
                if forecast.timestamps[lead] <= boundary
            ]
            if errors:
                losses[(forecast.series_ids[series_index], origin_key)] = fmean(errors)
    return losses


def calibration_history(
    rows: Sequence[DevRow], forecast_of: ForecastOf
) -> dict[tuple[int, int], list[tuple[CalibrationCell, np.ndarray]]]:
    """Per series and lead, the marginal-quantile cells used for ACI and CQR."""
    history: dict[tuple[int, int], list[tuple[CalibrationCell, np.ndarray]]] = {}
    for row in rows:
        forecast = forecast_of(row)
        example = row["example"]
        for series_index in range(len(forecast.series_ids)):
            for lead, target in enumerate(forecast.timestamps):
                try:
                    quantiles = _quantile_cell(forecast, series_index, lead)
                except ValueError:
                    continue
                cell = CalibrationCell(
                    split=row["split"],
                    origin=row["origin"],
                    target=target,
                    available_at=_utc(
                        example["actual_available_at"][series_index][lead]
                    ),
                    quantiles=quantiles,
                    actual=float(example["actual"][series_index][lead]),
                    scale=float(row["scales"][series_index]),
                )
                history.setdefault((series_index, lead), []).append((cell, quantiles))
    return history
