from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from forecast_anything.contracts import ForecastResult
from forecast_anything.providers.ensemble_pair import (
    PAIR_MEMBERS,
    PAIR_PROVIDER_ID,
    pair_forecast,
    pair_strategy,
)

BASE = datetime(2026, 1, 1, tzinfo=UTC)


def _example(index, actual, p28, p123, scale=1.0):
    origin = BASE + timedelta(days=index)
    return {
        "origin": origin.isoformat(),
        "series_ids": ["sales"],
        "series_scales": [scale],
        "actual": [[actual, actual + 0.5]],
        "predictions": {
            "timestral_28m": [[p28, p28 + 0.5]],
            "timestral_123m": [[p123, p123 + 0.5]],
        },
    }


def _examples(count):
    # 28M is exact, 123M is off by two units: the pair should lean toward 28M.
    return [
        _example(index, 10.0 + index, 10.0 + index, 12.0 + index)
        for index in range(count)
    ]


def _forecast(name, point, quantiles=None):
    timestamps = (BASE + timedelta(days=100),)
    return ForecastResult(
        provider_id=name,
        provider_revision="fixture",
        series_ids=("sales",),
        timestamps=timestamps,
        units=("count",),
        point=((point,),),
        quantiles=quantiles,
        paths=None,
        sample_group_id=None,
        assumptions=(),
    )


def test_fewer_than_five_development_origins_use_the_simple_average():
    examples = _examples(4)

    assert pair_strategy(examples) == "mean"

    forecasts = {
        "timestral_28m": _forecast("timestral_28m", 20.0),
        "timestral_123m": _forecast("timestral_123m", 24.0),
    }
    result, strategy = pair_forecast(forecasts, examples, series_scales=(1.0,))

    assert strategy == "mean"
    assert result.provider_id == PAIR_PROVIDER_ID
    assert result.point == ((22.0,),)


def test_pair_leans_toward_the_more_accurate_member_with_enough_origins():
    examples = _examples(10)

    strategy = pair_strategy(examples)
    forecasts = {
        "timestral_28m": _forecast("timestral_28m", 20.0),
        "timestral_123m": _forecast("timestral_123m", 22.0),
    }
    result, chosen = pair_forecast(forecasts, examples, series_scales=(1.0,))

    assert strategy in {"error_weighted", "stacking"}
    assert chosen == strategy
    assert result.point is not None
    assert abs(result.point[0][0] - 20.0) < abs(result.point[0][0] - 22.0)


def test_pair_quantiles_are_monotone_after_level_by_level_combination():
    examples = _examples(6)
    crossing_28m = {
        "0.1": ((18.0,),),
        "0.5": ((20.0,),),
        "0.9": ((19.0,),),
    }
    healthy_123m = {
        "0.1": ((17.0,),),
        "0.5": ((22.0,),),
        "0.9": ((25.0,),),
    }
    forecasts = {
        "timestral_28m": _forecast("timestral_28m", 20.0, crossing_28m),
        "timestral_123m": _forecast("timestral_123m", 22.0, healthy_123m),
    }

    result, _ = pair_forecast(forecasts, examples, series_scales=(1.0,))

    assert result.quantiles is not None
    levels = sorted(result.quantiles, key=float)
    values = np.asarray([result.quantiles[level][0][0] for level in levels])
    assert np.all(np.diff(values) >= 0)


def test_pair_requires_exactly_the_two_timestral_members():
    forecasts = {"timestral_28m": _forecast("timestral_28m", 20.0)}

    with pytest.raises(ValueError):
        pair_forecast(forecasts, _examples(6), series_scales=(1.0,))
    assert PAIR_MEMBERS == ("timestral_28m", "timestral_123m")
