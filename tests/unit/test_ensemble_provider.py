from datetime import UTC, datetime, timedelta

import pytest

from forecast_anything.contracts import (
    DomainError,
    ForecastRequest,
    ForecastResult,
    Observation,
)
from forecast_anything.providers.ensemble import EnsembleProvider, combine_forecasts
from forecast_anything.temporal import freeze

ORIGIN = datetime(2026, 11, 1, tzinfo=UTC)


def _forecast(provider, point, *, quantiles=None):
    horizon = len(point[0])
    return ForecastResult(
        provider_id=provider,
        provider_revision="fixture-v1",
        series_ids=("series",),
        timestamps=tuple(ORIGIN + timedelta(days=i + 1) for i in range(horizon)),
        units=("count",),
        point=tuple(tuple(row) for row in point),
        quantiles=quantiles,
        paths=None,
        sample_group_id=None,
        assumptions=("synthetic fixture",),
    )


def test_mean_and_median_preserve_common_quantile_levels():
    forecasts = {
        "a": _forecast(
            "a",
            ((1.0, 8.0),),
            quantiles={"0.1": ((0.0, 7.0),), "0.9": ((2.0, 9.0),)},
        ),
        "b": _forecast(
            "b",
            ((5.0, 4.0),),
            quantiles={"0.1": ((4.0, 3.0),), "0.9": ((6.0, 5.0),)},
        ),
        "c": _forecast(
            "c",
            ((10.0, 3.0),),
            quantiles={"0.1": ((9.0, 2.0),), "0.9": ((11.0, 4.0),)},
        ),
    }

    mean = combine_forecasts(forecasts, strategy="mean")
    median = combine_forecasts(forecasts, strategy="median")

    assert mean.point[0][0] == pytest.approx(16 / 3)
    assert mean.point[0][1] == pytest.approx(5.0)
    assert median.point == ((5.0, 4.0),)
    assert mean.quantiles["0.1"][0][0] == pytest.approx(13 / 3)
    assert mean.quantiles["0.1"][0][1] == pytest.approx(4.0)
    assert median.quantiles["0.9"] == ((6.0, 5.0),)


def test_error_weights_are_fitted_per_series_and_horizon_lead():
    forecasts = {
        "a": _forecast("a", ((1.0, 100.0),)),
        "b": _forecast("b", ((100.0, 1.0),)),
    }
    training = [
        {
            "series_ids": ["series"],
            "predictions": {"a": [[0.0, 10.0]], "b": [[10.0, 0.0]]},
            "actual": [[0.0, 0.0]],
        }
        for _ in range(5)
    ]

    result = combine_forecasts(
        forecasts, strategy="error_weighted", training_examples=training
    )

    assert result.point[0][0] < 50.5
    assert result.point[0][1] < 50.5
    assert "calibration_origins=5" in result.assumptions[-1]


def test_stacking_fits_simplex_weights_without_a_free_intercept():
    forecasts = {
        "a": _forecast("a", ((10.0,),)),
        "b": _forecast("b", ((0.0,),)),
    }
    training = [
        {
            "series_ids": ["series"],
            "predictions": {"a": [[float(x)]], "b": [[float((x % 3) * 5)]]},
            "actual": [[float(3 * x + 2)]],
        }
        for x in range(12)
    ]

    result = combine_forecasts(
        forecasts, strategy="stacking", training_examples=training
    )

    assert 0.0 <= result.point[0][0] <= 10.0
    assert result.quantiles is None


def test_forecasts_must_share_the_same_target_calendar():
    forecasts = {
        "a": _forecast("a", ((1.0, 2.0),)),
        "b": _forecast("b", ((3.0, 4.0),)).model_copy(
            update={
                "timestamps": (ORIGIN + timedelta(days=2), ORIGIN + timedelta(days=3))
            }
        ),
    }

    with pytest.raises(ValueError, match="same target calendar"):
        combine_forecasts(forecasts, strategy="mean")


def test_live_error_weighting_builds_backtests_only_from_available_history():
    class LastValue:
        def __init__(self, provider_id):
            self.provider_id = provider_id
            self.origins = []

        def capabilities(self):
            from forecast_anything.contracts import Capabilities

            return Capabilities(
                provider_id=self.provider_id,
                provider_revision="fixture-v1",
                representations=("point",),
                supports_known_future=False,
            )

        def forecast(self, request):
            observations = request.snapshot.observations
            self.origins.append(
                (request.snapshot.as_of, max(item.event_time for item in observations))
            )
            value = observations[-1].value
            return _forecast(
                self.provider_id,
                ((float(value),) * request.horizon,),
            ).model_copy(
                update={
                    "timestamps": tuple(
                        request.snapshot.as_of + timedelta(days=step + 1)
                        for step in range(request.horizon)
                    )
                }
            )

    observations = tuple(
        Observation(
            series_id="series",
            event_time=ORIGIN - timedelta(days=49 - index),
            available_at=ORIGIN - timedelta(days=49 - index),
            revision="1",
            value=float(index),
            unit="count",
        )
        for index in range(50)
    )
    snapshot = freeze(observations, ORIGIN)
    members = {name: LastValue(name) for name in ("a", "b")}
    request = ForecastRequest(
        snapshot=snapshot,
        horizon=2,
        frequency="1d",
        known_future=None,
        options={"strategy": "error_weighted"},
    )

    result = EnsembleProvider(members).forecast(request)

    assert result.provider_id == "ensemble"
    assert "calibration_origins=32" in result.assumptions[-1]
    assert all(
        event_time <= as_of
        for provider in members.values()
        for as_of, event_time in provider.origins
    )


def test_public_options_reject_arbitrary_and_future_training_examples():
    class MustNotRun:
        def __init__(self, provider_id):
            self.provider_id = provider_id
            self.calls = 0

        def capabilities(self):
            from forecast_anything.contracts import Capabilities

            return Capabilities(
                provider_id=self.provider_id,
                provider_revision="fixture-v1",
                representations=("point",),
                supports_known_future=False,
            )

        def forecast(self, request):
            self.calls += 1
            value = 0.0 if self.provider_id == "a" else 100.0
            return _forecast(self.provider_id, ((value,),)).model_copy(
                update={"timestamps": (request.snapshot.as_of + timedelta(days=1),)}
            )

    observations = tuple(
        Observation(
            series_id="series",
            event_time=ORIGIN - timedelta(days=11 - index),
            available_at=ORIGIN - timedelta(days=11 - index),
            revision="1",
            value=float(index),
            unit="count",
        )
        for index in range(12)
    )
    snapshot = freeze(observations, ORIGIN)
    examples = [
        {
            "origin": (ORIGIN + timedelta(days=100)).isoformat(),
            "series_ids": ["series"],
            "predictions": {"a": [[-1e9]], "b": [[1e9]]},
            "actual": [[-1e9]],
        },
        {
            "origin": "arbitrary-unverified-origin",
            "series_ids": ["series"],
            "predictions": {"a": [[-1e9]], "b": [[1e9]]},
            "actual": [[-1e9]],
        },
    ]
    members = {name: MustNotRun(name) for name in ("a", "b")}
    request = ForecastRequest(
        snapshot=snapshot,
        horizon=1,
        frequency="1d",
        known_future=None,
        options={
            "strategy": "error_weighted",
            "members": ["a", "b"],
            "training_examples": examples,
        },
    )

    with pytest.raises(DomainError) as error:
        EnsembleProvider(members).forecast(request)

    assert error.value.code == "unsupported_options"
    assert all(provider.calls == 0 for provider in members.values())


@pytest.mark.parametrize(
    "member,variable",
    [
        ("timestral_28m", "FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED"),
        ("timestral_123m", "FORECAST_ANYTHING_TIMESTRAL_123M_WEIGHTS_APPROVED"),
    ],
)
def test_timestral_ensemble_members_require_their_own_approval(
    monkeypatch, member, variable
):
    class MustNotRun:
        def capabilities(self):
            from forecast_anything.contracts import Capabilities

            return Capabilities(
                provider_id="timestral",
                provider_revision="fixture-v1",
                representations=("point", "marginal_quantiles"),
                supports_known_future=True,
            )

        def forecast(self, request):
            raise AssertionError("approval must be checked before forecast")

    monkeypatch.delenv(variable, raising=False)
    request = ForecastRequest(
        snapshot=freeze(
            (
                Observation(
                    series_id="series",
                    event_time=ORIGIN - timedelta(days=1),
                    available_at=ORIGIN - timedelta(days=1),
                    revision="1",
                    value=1.0,
                    unit="count",
                ),
            ),
            ORIGIN,
        ),
        horizon=1,
        frequency="1d",
        known_future=None,
        options={"members": [member]},
    )

    with pytest.raises(DomainError) as error:
        EnsembleProvider({member: MustNotRun()}).forecast(request)

    assert error.value.code == "timestral_weights_not_approved"
    assert error.value.details["required_environment_variable"] == variable
