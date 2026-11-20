import copy
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from forecast_anything.contracts import (
    ForecastRequest,
    ForecastResult,
    Observation,
    Snapshot,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchmarks.phase1b_pipeline import build_ablation
from benchmarks.phase5_covariates import (
    calendar_cov_v2_snapshot,
    channel_ids,
    kind_of,
    provider_names,
)
from benchmarks.phase5_report import phase5_report

BASE = (
    "seasonal_naive",
    "ets",
    "theta",
    "autoarima",
    "timestral_28m",
    "timestral_123m",
)
COV = ("timestral_28m_cov_v2", "timestral_123m_cov_v2")
LEVELS = (0.1, 0.5, 0.9)


def _forecast(provider, point, quantiles=True):
    return ForecastResult(
        provider_id=provider,
        provider_revision="fixture-v1",
        series_ids=("series",),
        timestamps=(point[0],),
        units=("count",),
        point=((point[1],),),
        quantiles={
            str(level): ((point[1] + (level - 0.5) * 20.0,),) for level in LEVELS
        }
        if quantiles
        else None,
        paths=None,
        sample_group_id=None,
        assumptions=("synthetic fixture",),
    ).model_dump(mode="json")


def _artifact(index, split, cov_gain):
    origin = datetime(2020, 1, 1, tzinfo=UTC) + timedelta(days=index * 7)
    target = origin + timedelta(days=1)
    actual = 100.0 + index
    forecasts = {}
    for position, provider in enumerate(BASE):
        point = (target, actual - 1.0 - position * 0.1)
        forecasts[provider] = _forecast(
            provider, point, provider.startswith("timestral")
        )
    for name in COV:
        forecasts[name] = _forecast(name, (target, actual - cov_gain), True)
    recent = [
        {
            "event_time": (origin - timedelta(days=27 - lag)).isoformat(),
            "available_at": (origin - timedelta(days=27 - lag)).isoformat(),
            "value": 73.0 + lag,
            "unit": "count",
        }
        for lag in range(28)
    ]
    return {
        "dataset": "tiny",
        "domain": "tiny",
        "split": split,
        "origin": origin.isoformat(),
        "target_times": [target.isoformat()],
        "series_ids": ["series"],
        "horizon": 1,
        "period": 7,
        "stride": 7,
        "frequency": "1d",
        "actual": [[actual]],
        "actual_available_at": [[target.isoformat()]],
        "series_context": {"series": {"history_scale": 1.0, "recent_history": recent}},
        "known_future": {},
        "forecasts": forecasts,
    }


def _rows(exploration=20, cov_gain=0.5, perturbed=False):
    rows = [_artifact(index, "exploration", cov_gain) for index in range(exploration)]
    rows += [_artifact(index, "selection", cov_gain) for index in range(20, 23)]
    if perturbed:
        # Only the recorded selection actuals change; the forecasts stay fixed.
        for row in rows:
            if row["split"] == "selection":
                row["actual"] = [
                    [value * 1.7 + 9.0 for value in series] for series in row["actual"]
                ]
    return rows


def test_covariate_candidate_replaces_the_simple_model_on_stable_development_gain():
    decision = build_ablation(copy.deepcopy(_rows()))["auto_selection"]["tiny:1"]

    challenge = next(
        item
        for item in decision["challenges"]
        if item["name"] == "timestral_28m_cov_v2"
    )
    assert challenge["replaced"] is True
    assert challenge["lower"] > 0
    assert challenge["crps_ok"] is True
    assert decision["level"] >= 2


def test_selection_actuals_do_not_change_the_covariate_choice():
    original = build_ablation(copy.deepcopy(_rows()))["auto_selection"]
    perturbed = build_ablation(copy.deepcopy(_rows(perturbed=True)))["auto_selection"]

    assert original["tiny:1"]["selected"] == perturbed["tiny:1"]["selected"]
    assert original["tiny:1"]["challenges"] == perturbed["tiny:1"]["challenges"]
    assert original["tiny:1"]["reliability"] == perturbed["tiny:1"]["reliability"]
    assert original["tiny:1"]["blocks_won"] == perturbed["tiny:1"]["blocks_won"]


def test_fewer_than_eight_development_origins_keep_the_simplest_model():
    decision = build_ablation(copy.deepcopy(_rows(exploration=5)))["auto_selection"]

    assert decision["tiny:1"]["selected"] == "timestral_28m"
    assert decision["tiny:1"]["reason"] == "fewer_than_8_origins"


def test_fase5a_acceptance_fails_without_covariate_references_and_counts_holdout_zero():
    report = build_ablation(copy.deepcopy(_rows()))
    phase5 = phase5_report(
        report["origin_scores"],
        report["summary"],
        report["auto_selection"],
        _rows(),
    )

    assert phase5["holdout_forecasts"] == 0
    assert phase5["holdout_score_rows"] == 0
    assert (
        phase5["acceptance"]["fase5a_pipeline_auto_beats_best_nocov"]["passed"] is False
    )


def test_provider_names_follow_the_plan_by_dataset():
    assert provider_names("m5_hierarchy") == (
        "timestral_28m_nocov",
        "timestral_28m_cov_v2",
        "timestral_123m_nocov",
        "timestral_123m_cov_v2",
    )
    assert provider_names("energy_active") == (
        "timestral_28m_cov_v2",
        "timestral_123m_cov_v2",
    )
    assert provider_names("m4_daily") == ()
    assert kind_of("timestral_123m_cov_v2") == ("timestral_123m", "cov_v2")
    assert kind_of("timestral_28m_nocov") == ("timestral_28m", "nocov")


def _job(dataset, frequency, origin, targets, partition="selection"):
    return SimpleNamespace(
        dataset=dataset,
        frequency=frequency,
        partition=partition,
        origin=origin,
        targets=targets,
    )


def _request(origin, step, history_count, horizon):
    observations = tuple(
        Observation(
            series_id="series",
            event_time=origin - step * (history_count - index),
            available_at=origin - step * (history_count - index),
            revision="v1",
            value=1.0,
            unit="count",
        )
        for index in range(history_count)
    )
    return ForecastRequest(
        snapshot=Snapshot(
            snapshot_id="s", as_of=origin, observations=observations, assumptions=()
        ),
        horizon=horizon,
        frequency="1h" if step == timedelta(hours=1) else "1d",
        known_future=None,
        options={},
    )


def test_energy_covariates_cover_history_and_horizon_with_french_holidays():
    origin = datetime(2009, 5, 20, 22, tzinfo=UTC)
    step = timedelta(hours=1)
    request = _request(origin, step, 48, 24)
    targets = tuple(origin + step * (k + 1) for k in range(24))
    job = _job("energy_active", "1h", origin, targets)

    snapshot = calendar_cov_v2_snapshot(job, request)

    times = {item.event_time for item in snapshot.observations}
    history = {item.event_time for item in request.snapshot.observations}
    assert times == history | set(targets)
    assert all(item.available_at <= origin for item in snapshot.observations)
    holiday = {
        item.event_time.date(): item.value
        for item in snapshot.observations
        if item.series_id == "calendar_holiday_fr"
    }
    assert holiday[datetime(2009, 5, 21).date()] == 1.0
    assert holiday[datetime(2009, 5, 19).date()] == 0.0


def test_wikipedia_covariates_flag_the_christmas_season():
    origin = datetime(2010, 1, 3, tzinfo=UTC)
    step = timedelta(days=1)
    request = _request(origin, step, 20, 7)
    targets = tuple(origin + step * (k + 1) for k in range(7))
    job = _job("wikipedia", "1d", origin, targets)

    snapshot = calendar_cov_v2_snapshot(job, request)

    flags = {
        item.event_time.date(): item.value
        for item in snapshot.observations
        if item.series_id == "calendar_christmas_season"
    }
    assert flags[datetime(2010, 1, 1).date()] == 1.0
    assert flags[datetime(2009, 12, 31).date()] == 1.0
    assert flags[datetime(2009, 12, 23).date()] == 0.0
    assert set(channel_ids("wikipedia", "cov_v2")) == {
        "calendar_weekday_sin",
        "calendar_weekday_cos",
        "calendar_annual_sin",
        "calendar_annual_cos",
        "calendar_christmas_season",
    }


def test_observations_returned_by_the_base_forecast_type_keep_their_fields():
    # Guard for the forecast dictionaries the phase 5 checkpoint writes.
    payload = _forecast("timestral_28m_cov_v2", (datetime(2020, 1, 2, tzinfo=UTC), 1.0))
    assert ForecastResult.model_validate(payload).provider_id == "timestral_28m_cov_v2"
