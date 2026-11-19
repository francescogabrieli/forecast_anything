from datetime import UTC, datetime, timedelta

from forecast_anything.contracts import ForecastResult
from forecast_anything.providers.pipeline_calibration import calibrate_forecast


def test_insufficient_mature_cells_keep_product_quantiles_unchanged():
    origin = datetime(2026, 11, 1, tzinfo=UTC)
    forecast = ForecastResult(
        provider_id="pipeline",
        provider_revision="fixture-v1",
        series_ids=("series",),
        timestamps=(origin + timedelta(days=1),),
        units=("count",),
        point=((10.0,),),
        quantiles={
            "0.1": ((7.0,),),
            "0.5": ((10.0,),),
            "0.9": ((13.0,),),
        },
        paths=None,
        sample_group_id=None,
        assumptions=(),
    )

    result = calibrate_forecast(forecast, {}, method="aci", gamma=0.01, origin=origin)

    assert result.quantiles == forecast.quantiles
    assert "uncalibrated_cells=1" in result.assumptions[-1]
