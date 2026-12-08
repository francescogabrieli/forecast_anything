"""Offline stand-ins for the demo: a quantile model, a synthetic public series, and a fixed fetch.

The demo's only network reads are the public connector's fetches; these helpers
replace them, so no test reaches npm, PyPI, Wikimedia or Hugging Face.
"""

from datetime import UTC, datetime, timedelta

from forecast_anything.contracts import Capabilities, ForecastRequest, ForecastResult
from forecast_anything.providers.baseline import SeasonalNaiveProvider

DAYS = 730
BAND = 25.0


class QuantileNaive(SeasonalNaiveProvider):
    """Seasonal naive plus a fixed 10-90% band, standing in for Timestral in its slot.

    It answers under the "timestral" provider id, which the backtest plan requires
    of the selected model, so coverage is evaluable offline.
    """

    def capabilities(self) -> Capabilities:
        return Capabilities(
            provider_id="timestral",
            provider_revision="test",
            representations=("point", "marginal_quantiles"),
            supports_known_future=False,
        )

    def forecast(self, request: ForecastRequest) -> ForecastResult:
        result = super().forecast(request)
        point = result.point

        def shifted(amount: float):
            return tuple(tuple(value + amount for value in row) for row in point)

        return result.model_copy(
            update={
                "provider_id": "timestral",
                "provider_revision": "test",
                "quantiles": {
                    "0.1": shifted(-BAND),
                    "0.5": point,
                    "0.9": shifted(BAND),
                },
            }
        )

    def check_model(self) -> dict:
        return {"status": "cached", "weights_license": "test licence"}

    def verify_cached_model(self) -> None:
        return None


def synthetic_rows(days: int = DAYS) -> list[dict]:
    """Daily values ending yesterday (UTC), with a weekly rhythm and a slow trend."""
    last = datetime.now(UTC).date() - timedelta(days=1)
    rows = []
    for offset in range(days):
        day = last - timedelta(days=days - 1 - offset)
        value = 1000 + (offset % 7) * 40 + offset // 3 + (offset * 37) % 23
        rows.append({"date": day.isoformat(), "value": value})
    return rows


def fetch_nothing(*_args, **_kwargs):
    raise AssertionError("the demo must not read the network in this test")
