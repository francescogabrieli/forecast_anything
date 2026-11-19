import math
from datetime import UTC, datetime, timedelta

from forecast_anything.contracts import (
    Capabilities,
    ForecastRequest,
    ForecastResult,
    Observation,
    Snapshot,
)
from forecast_anything.providers.pipeline import ForecastPipelineProvider

ORIGIN = datetime(2026, 11, 30, tzinfo=UTC)
COUNT = 60
PERTURB_FROM = 50  # observations from this index are targets of selection origins


class SpreadMember:
    """Deterministic member with quantiles; history-dependent so backtests differ."""

    def __init__(self, provider_id: str, bias: float):
        self.provider_id = provider_id
        self.bias = bias

    def capabilities(self) -> Capabilities:
        return Capabilities(
            provider_id=self.provider_id,
            provider_revision="fixture-v1",
            representations=("point", "marginal_quantiles"),
            supports_known_future=False,
        )

    def forecast(self, request: ForecastRequest) -> ForecastResult:
        history = [
            float(row.value)
            for row in request.snapshot.observations
            if row.series_id == "sales" and row.value is not None
        ]
        centre = history[-1] + self.bias + 0.1 * (sum(history[-7:]) / 7.0)
        timestamps = tuple(
            request.snapshot.as_of + timedelta(days=step + 1)
            for step in range(request.horizon)
        )
        return ForecastResult(
            provider_id=self.provider_id,
            provider_revision="fixture-v1",
            series_ids=("sales",),
            timestamps=timestamps,
            units=("count",),
            point=((centre,) * request.horizon,),
            quantiles={
                "0.1": ((centre - 2.0,) * request.horizon,),
                "0.5": ((centre,) * request.horizon,),
                "0.9": ((centre + 2.0,) * request.horizon,),
            },
            paths=None,
            sample_group_id=None,
            assumptions=(),
        )


def _value(index: int, perturbed: bool) -> float:
    base = 50.0 + 3.0 * math.sin(index / 2.0) + 0.2 * index
    if perturbed and index >= PERTURB_FROM:
        return base * 1.8 + 15.0
    return base


def _request(options: dict, perturbed: bool = False) -> ForecastRequest:
    observations = tuple(
        Observation(
            series_id="sales",
            event_time=ORIGIN - timedelta(days=COUNT - index - 1),
            available_at=ORIGIN - timedelta(days=COUNT - index - 1),
            revision="v1",
            value=_value(index, perturbed),
            unit="count",
        )
        for index in range(COUNT)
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


def _options(**overrides) -> dict:
    options = {
        "members": ["timestral_28m", "ets"],
        "max_training_origins": 20,
        "strategy": "stacking",
        "weight_scope": "global",
    }
    options.update(overrides)
    return options


def _provider() -> ForecastPipelineProvider:
    return ForecastPipelineProvider(
        {
            "timestral_28m": SpreadMember("timestral_28m", 0.2),
            "timestral_123m": SpreadMember("timestral_123m", -0.1),
            "ets": SpreadMember("ets", 0.5),
        }
    )


def _decision(result: ForecastResult) -> str:
    return next(
        item
        for item in result.assumptions
        if item.startswith("pipeline_auto_selection=")
    )


def _fields(decision: str) -> tuple[str, str]:
    parts = decision.split("; ")
    chosen = parts[0].split("=", 1)[1]
    scores = next(part for part in parts if part.startswith("candidate_scores="))
    return chosen, scores


def test_timestral_123m_candidates_are_excluded_without_error_when_gate_is_off(
    monkeypatch,
):
    monkeypatch.setenv("FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED", "1")
    monkeypatch.delenv(
        "FORECAST_ANYTHING_TIMESTRAL_123M_WEIGHTS_APPROVED", raising=False
    )

    result = _provider().forecast(_request(_options()))

    scores = _fields(_decision(result))[1]
    assert "timestral_28m:" in scores
    assert "timestral_123m:" not in scores
    assert "ensemble_timestral_pair:" not in scores
    assert "pipeline_timestral_123m:" not in scores


def test_gate_on_adds_the_123m_candidates_to_the_development_choice(monkeypatch):
    monkeypatch.setenv("FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED", "1")
    monkeypatch.setenv("FORECAST_ANYTHING_TIMESTRAL_123M_WEIGHTS_APPROVED", "1")

    result = _provider().forecast(_request(_options()))

    chosen, scores = _fields(_decision(result))
    assert chosen in {
        "timestral_28m",
        "timestral_123m",
        "ensemble_timestral_pair",
        "pipeline_timestral_28m",
        "pipeline_timestral_123m",
    }
    for name in (
        "timestral_28m",
        "timestral_123m",
        "ensemble_timestral_pair",
        "pipeline_timestral_28m",
        "pipeline_timestral_123m",
    ):
        assert f"{name}:mae=" in scores
    assert "development_split=exploration" in _decision(result)


def test_changing_selection_half_actuals_does_not_change_the_choice(monkeypatch):
    monkeypatch.setenv("FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED", "1")
    monkeypatch.setenv("FORECAST_ANYTHING_TIMESTRAL_123M_WEIGHTS_APPROVED", "1")

    original = _provider().forecast(_request(_options()))
    perturbed = _provider().forecast(_request(_options(), perturbed=True))

    assert _fields(_decision(original)) == _fields(_decision(perturbed))


def test_pipeline_auto_still_returns_a_forecast_when_123m_is_absent(monkeypatch):
    monkeypatch.setenv("FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED", "1")
    provider = ForecastPipelineProvider(
        {
            "timestral_28m": SpreadMember("timestral_28m", 0.2),
            "ets": SpreadMember("ets", 0.5),
        }
    )

    result = provider.forecast(_request(_options()))

    assert result.point is not None
    assert _fields(_decision(result))[0] in {"timestral_28m", "pipeline_timestral_28m"}
