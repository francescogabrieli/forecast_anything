from datetime import UTC, datetime, timedelta

import pytest

from forecast_anything.contracts import Observation, Snapshot
from forecast_anything.evaluation.residual_features import build_residual_features

ORIGIN = datetime(2026, 11, 1, tzinfo=UTC)
DAY = timedelta(days=1)


def _observation(series_id, event_time, available_at, value):
    return Observation(
        series_id=series_id,
        event_time=event_time,
        available_at=available_at,
        revision="v1",
        value=value,
        unit="count",
    )


def test_feature_vector_uses_only_history_and_available_target_covariates():
    history = [
        _observation("sales", ORIGIN - i * DAY, ORIGIN - i * DAY, float(i))
        for i in range(1, 8)
    ]
    known = Snapshot(
        snapshot_id="known",
        as_of=ORIGIN,
        observations=(_observation("price", ORIGIN + DAY, ORIGIN, 3.5),),
        assumptions=(),
    )

    features = build_residual_features(
        history,
        series_id="sales",
        origin=ORIGIN,
        target=ORIGIN + DAY,
        step=DAY,
        known_future=known,
        covariate_ids=("price",),
    )

    assert features[-1] == 3.5
    assert all(value == value for value in features)


def test_unavailable_target_covariate_is_rejected_before_feature_construction():
    known = Snapshot(
        snapshot_id="known",
        as_of=ORIGIN + DAY,
        observations=(_observation("price", ORIGIN + DAY, ORIGIN + 2 * DAY, 999.0),),
        assumptions=(),
    )

    with pytest.raises(ValueError, match="unavailable"):
        build_residual_features(
            (),
            series_id="sales",
            origin=ORIGIN,
            target=ORIGIN + DAY,
            step=DAY,
            known_future=known,
            covariate_ids=("price",),
        )


def test_configured_us_holiday_is_exposed_as_a_calendar_feature():
    features = build_residual_features(
        (),
        series_id="sales",
        origin=datetime(2026, 11, 25, tzinfo=UTC),
        target=datetime(2026, 11, 26, tzinfo=UTC),
        step=DAY,
        holiday_calendar="US",
    )

    assert features[7] == 1.0
