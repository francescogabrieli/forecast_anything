from datetime import UTC, datetime, timedelta

from forecast_anything.contracts import ForecastResult
from forecast_anything.providers.ensemble import combine_forecasts

ORIGIN = datetime(2026, 11, 1, tzinfo=UTC)


def _forecast(provider, point, quantiles):
    return ForecastResult(
        provider_id=provider,
        provider_revision="fixture-v1",
        series_ids=("series",),
        timestamps=(ORIGIN + timedelta(days=1),),
        units=("count",),
        point=((float(point),),),
        quantiles=quantiles,
        paths=None,
        sample_group_id=None,
        assumptions=("synthetic fixture",),
    )


def test_quantile_provider_is_recentered_when_other_members_are_point_only():
    forecasts = {
        "distribution": _forecast(
            "distribution", 0.0, {"0.1": ((-2.0,),), "0.9": ((2.0,),)}
        ),
        "point": _forecast("point", 10.0, None),
    }

    result = combine_forecasts(forecasts, strategy="mean")

    assert result.point == ((5.0,),)
    assert result.quantiles == {"0.1": ((3.0,),), "0.9": ((7.0,),)}


def test_ensemble_repairs_crossing_marginal_quantiles():
    forecast = _forecast(
        "crossing",
        5.0,
        {"0.1": ((6.0,),), "0.5": ((3.0,),), "0.9": ((8.0,),)},
    )

    result = combine_forecasts({"only": forecast}, strategy="mean")

    assert result.quantiles["0.1"][0][0] <= result.quantiles["0.5"][0][0]
    assert result.quantiles["0.5"][0][0] <= result.quantiles["0.9"][0][0]


def test_stacking_vincentizes_quantiles_with_its_point_weights():
    forecasts = {
        "a": _forecast(
            "a",
            0.0,
            {"0.1": ((-2.0,),), "0.5": ((0.0,),), "0.9": ((2.0,),)},
        ),
        "b": _forecast(
            "b",
            10.0,
            {"0.1": ((8.0,),), "0.5": ((10.0,),), "0.9": ((12.0,),)},
        ),
    }
    example = {
        "series_ids": ["series"],
        "predictions": {"a": [[0.0]], "b": [[10.0]]},
        "actual": [[0.0]],
    }

    result = combine_forecasts(
        forecasts,
        strategy="stacking",
        training_examples=[example] * 8,
    )

    assert result.quantiles is not None
    assert result.quantiles["0.5"] == result.point
    assert result.quantiles["0.1"][0][0] < result.quantiles["0.9"][0][0]
