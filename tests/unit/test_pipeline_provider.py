from datetime import UTC, datetime, timedelta

import pytest

from forecast_anything.contracts import (
    Capabilities,
    DomainError,
    ForecastRequest,
    ForecastResult,
    Observation,
    Snapshot,
)
from forecast_anything.evaluation.conformal import ANCHORS
from forecast_anything.providers.baseline import SeasonalNaiveProvider
from forecast_anything.providers.pipeline import ForecastPipelineProvider
from forecast_anything.providers.pipeline_backtest import known_future_at
from forecast_anything.providers.pipeline_options import (
    PipelineOptions,
    seasonal_period_for_frequency,
)

ORIGIN = datetime(2026, 11, 30, tzinfo=UTC)


def _request(options, count=40):
    observations = tuple(
        Observation(
            series_id="sales",
            event_time=ORIGIN - timedelta(days=count - index - 1),
            available_at=ORIGIN - timedelta(days=count - index - 1),
            revision="v1",
            value=float(index + 1),
            unit="count",
        )
        for index in range(count)
    )
    return ForecastRequest(
        snapshot=Snapshot(
            snapshot_id="snapshot",
            as_of=ORIGIN,
            observations=observations,
            assumptions=(),
        ),
        horizon=1,
        frequency="1d",
        known_future=None,
        options=options,
    )


def test_pipeline_composes_member_and_global_residual_correction():
    provider = ForecastPipelineProvider({"seasonal_naive": SeasonalNaiveProvider(7)})
    request = _request(
        {
            "members": ["seasonal_naive"],
            "strategy": "stacking",
            "weight_scope": "global",
            "auto_select": False,
            "residual_correction": True,
            "calibration": "none",
        }
    )

    result = provider.forecast(request)

    assert result.provider_id == "pipeline"
    assert result.provider_revision == provider.capabilities().provider_revision
    assert result.point is not None and len(result.point) == 1
    assert any(
        "global ridge residual correction" in item for item in result.assumptions
    )


def test_unapproved_timestral_member_fails_before_model_loading(monkeypatch):
    monkeypatch.delenv("FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED", raising=False)
    called = False

    class UnavailableTimestral:
        def capabilities(self):
            return Capabilities(
                provider_id="timestral",
                provider_revision="fixture",
                representations=("point", "marginal_quantiles"),
                supports_known_future=True,
            )

        def forecast(self, request):
            nonlocal called
            called = True
            raise AssertionError("approval must be checked before forecast")

    provider = ForecastPipelineProvider({"timestral_28m": UnavailableTimestral()})
    with pytest.raises(DomainError) as error:
        provider.forecast(_request({"members": ["timestral_28m"]}))

    assert error.value.code == "timestral_weights_not_approved"
    assert error.value.details["required_environment_variable"] == (
        "FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED"
    )
    assert not called


def test_full_pipeline_calibrates_residual_corrected_quantiles():
    class QuantileMember:
        def capabilities(self):
            return Capabilities(
                provider_id="quantile_fixture",
                provider_revision="fixture-v1",
                representations=("point", "marginal_quantiles"),
                supports_known_future=False,
            )

        def forecast(self, request):
            groups = request.snapshot.observations
            value = float(groups[-1].value)
            return ForecastResult(
                provider_id="quantile_fixture",
                provider_revision="fixture-v1",
                series_ids=("sales",),
                timestamps=(request.snapshot.as_of + timedelta(days=1),),
                units=("count",),
                point=((value,),),
                quantiles={
                    str(level): ((value + (float(level) - 0.5) * 10.0,),)
                    for level in ANCHORS
                },
                paths=None,
                sample_group_id=None,
                assumptions=("synthetic quantile member",),
            )

    provider = ForecastPipelineProvider({"quantile": QuantileMember()})
    assert "marginal_quantiles" in provider.capabilities().representations
    result = provider.forecast(
        _request(
            {
                "members": ["quantile"],
                "strategy": "mean",
                "auto_select": False,
                "residual_correction": True,
                "calibration": "cqr",
            }
        )
    )

    assert result.quantiles is not None
    assert set(result.quantiles) == {str(level) for level in ANCHORS}
    assert result.quantiles["0.5"] == result.point
    assert any(
        "pipeline marginal quantile calibration=cqr" in item
        for item in result.assumptions
    )


def test_default_auto_selection_records_timestral_28m_choice(monkeypatch):
    class TrendMember:
        def __init__(self, provider_id, increment):
            self.provider_id = provider_id
            self.increment = increment

        def capabilities(self):
            return Capabilities(
                provider_id=self.provider_id,
                provider_revision="fixture-v1",
                representations=("point",),
                supports_known_future=False,
            )

        def forecast(self, request):
            history = [
                row.value
                for row in request.snapshot.observations
                if row.series_id == "sales" and row.value is not None
            ]
            value = float(history[-1]) + self.increment
            return ForecastResult(
                provider_id=self.provider_id,
                provider_revision="fixture-v1",
                series_ids=("sales",),
                timestamps=(request.snapshot.as_of + timedelta(days=1),),
                units=("count",),
                point=((value,),),
                quantiles=None,
                paths=None,
                sample_group_id=None,
                assumptions=(),
            )

    monkeypatch.setenv("FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED", "1")
    provider = ForecastPipelineProvider(
        {
            "timestral_28m": TrendMember("timestral_28m", 1.0),
            "ets": TrendMember("ets", -1_000.0),
        }
    )

    result = provider.forecast(
        _request(
            {
                "members": ["timestral_28m", "ets"],
                "strategy": "stacking",
                "calibration": "none",
            }
        )
    )

    assert result.point == ((41.0,),)
    assert any(
        "pipeline_auto_selection=timestral_28m" in item for item in result.assumptions
    )


@pytest.mark.parametrize(
    "options,code",
    [
        ({"unrecognized": True}, "unsupported_pipeline_options"),
        ({"calibration": "random"}, "invalid_pipeline_calibration"),
        ({"weight_scope": "domain"}, "invalid_pipeline_weight_scope"),
    ],
)
def test_pipeline_options_return_structured_validation_errors(options, code):
    provider = ForecastPipelineProvider({"seasonal_naive": SeasonalNaiveProvider(7)})
    with pytest.raises(DomainError) as error:
        provider.forecast(_request({"members": ["seasonal_naive"], **options}))
    assert error.value.code == code


def test_pipeline_options_default_to_aci_and_global_weights():
    options = PipelineOptions.parse({}, {"timestral_28m", "ets"})

    assert options.calibration == "aci"
    assert options.weight_scope == "global"
    assert options.aci_gamma == 0.01
    assert options.residual_correction is False
    assert options.auto_select is True


@pytest.mark.parametrize(
    "frequency,period",
    [("1h", 24), ("1d", 7), ("1w", 52), ("1mo", 12)],
)
def test_pipeline_infers_seasonal_period_from_frequency(frequency, period):
    assert seasonal_period_for_frequency(frequency) == period


def test_caller_can_declare_a_seasonal_period():
    assert seasonal_period_for_frequency("1d", 14) == 14


def test_rolling_known_future_drops_covariates_not_available_at_origin():
    origin = ORIGIN - timedelta(days=1)
    targets = (origin + timedelta(days=1), origin + timedelta(days=2))
    known = Snapshot(
        snapshot_id="known",
        as_of=ORIGIN,
        observations=tuple(
            Observation(
                series_id="snap_CA",
                event_time=target,
                available_at=ORIGIN,
                revision="v1",
                value=1.0,
                unit="flag",
            )
            for target in targets
        ),
        assumptions=(),
    )
    request = _request({"members": ["seasonal_naive"]}).model_copy(
        update={"known_future": known}
    )

    assert known_future_at(request, origin, targets) is None
    matured = Snapshot(
        snapshot_id="known-matured",
        as_of=origin,
        observations=tuple(
            row.model_copy(update={"available_at": origin})
            for row in known.observations
        ),
        assumptions=(),
    )
    request = request.model_copy(update={"known_future": matured})

    projected = known_future_at(request, origin, targets)

    assert projected is not None
    assert all(row.available_at <= origin for row in projected.observations)
    assert tuple(row.event_time for row in projected.observations) == targets
