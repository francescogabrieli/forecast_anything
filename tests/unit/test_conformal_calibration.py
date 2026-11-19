from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from forecast_anything.evaluation.conformal import (
    AdaptiveCQR,
    CalibrationCell,
    QuantileGrid,
    cqr_offsets,
    fit_scores,
    quantile_crps,
)

ORIGIN = datetime(2020, 1, 1, tzinfo=UTC)
DAY = timedelta(days=1)
GRID = QuantileGrid((0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95))
POINT = np.zeros(7)


def test_cqr_uses_finite_sample_rank_and_retains_negative_scores():
    pools = np.tile(np.arange(-10.0, 10.0), (3, 1))
    assert cqr_offsets(pools) == pytest.approx((0, 6, 8))


def test_development_fit_uses_only_available_development_outcomes():
    cells = [
        CalibrationCell(
            "exploration", ORIGIN - 3 * DAY, ORIGIN - DAY, ORIGIN, POINT, 3
        ),
        CalibrationCell(
            "exploration", ORIGIN - 2 * DAY, ORIGIN - DAY, ORIGIN + DAY, POINT, 999
        ),
        CalibrationCell(
            "selection", ORIGIN - 2 * DAY, ORIGIN - DAY, ORIGIN, POINT, 888
        ),
    ]
    assert fit_scores(GRID, cells, ORIGIN).tolist() == [[3e12], [3e12], [3e12]]
    with pytest.raises(ValueError, match="holdout"):
        CalibrationCell("final", ORIGIN, ORIGIN + DAY, ORIGIN + DAY, POINT, 99)


def test_adaptive_updates_once_at_availability_and_uses_issued_bounds():
    engine = AdaptiveCQR(GRID, np.tile(np.arange(100.0), (3, 1)), gamma=0.05)
    first = engine.issue(ORIGIN, POINT)
    engine.enqueue(
        CalibrationCell(
            "selection", ORIGIN, ORIGIN + DAY, ORIGIN + 2 * DAY, POINT, 1000
        ),
        first,
    )
    assert engine.issue(ORIGIN + DAY, POINT) == pytest.approx(first)
    assert engine.update_count == 0
    updated = engine.issue(ORIGIN + 2 * DAY, POINT)
    assert engine.update_count == 1
    assert updated[-1] > first[-1]
    assert engine.issue(ORIGIN + 3 * DAY, POINT) == pytest.approx(updated)
    assert engine.update_count == 1
    with pytest.raises(ValueError, match="chronological"):
        engine.issue(ORIGIN + DAY, POINT)


def test_adaptive_development_replay_accepts_only_scorable_feedback():
    engine = AdaptiveCQR(GRID, np.tile(np.arange(100.0), (3, 1)), gamma=0.01)
    issued = engine.issue(ORIGIN, POINT)

    engine.enqueue(
        CalibrationCell(
            "exploration", ORIGIN, ORIGIN + DAY, ORIGIN + 2 * DAY, POINT, 1000
        ),
        issued,
    )

    assert engine.issue(ORIGIN + 2 * DAY, POINT).shape == POINT.shape
    assert engine.update_count == 1


def test_nesting_repair_preserves_median_and_keeps_quantiles_finite():
    adjusted = GRID.adjust(np.arange(7.0), (2, -20, -100))
    assert adjusted[3] == 3.0
    assert np.isfinite(adjusted).all()
    assert np.all(np.diff(adjusted) >= 0)
    assert adjusted[0] <= -8 and adjusted[-1] >= 14


def test_nesting_repair_handles_rounding_crossings_at_calibrated_anchors():
    values = np.array(
        [
            4.499319546172421,
            6.775117727782525,
            14.595648225186304,
            15.09644542383863,
            18.276282368071872,
            20.1705271393732,
            24.49355106537465,
        ]
    )
    adjusted = GRID.adjust(
        values, (-0.18576637391860853, -1.1678281486333484, -0.37973441127816676)
    )
    assert adjusted[GRID.median] == values[GRID.median]
    assert np.isfinite(adjusted).all()
    assert np.all(np.diff(adjusted) >= 0)


def test_crps_exact_for_constant_and_piecewise_linear_quantiles():
    assert quantile_crps((0.25, 0.75), np.array([4.0, 4.0]), 7) == pytest.approx(3)
    # Quantile function U(0,1) with atoms of 0.25 at both endpoints.
    assert quantile_crps((0.25, 0.75), np.array([0.0, 1.0]), 0.5) == pytest.approx(
        7 / 48
    )


def test_adaptive_does_not_use_late_feedback_when_newer_forecast_matures_first():
    engine = AdaptiveCQR(GRID, np.tile(np.arange(100.0), (3, 1)), gamma=0.05)
    old = engine.issue(ORIGIN, POINT)
    engine.enqueue(
        CalibrationCell(
            "selection", ORIGIN, ORIGIN + DAY, ORIGIN + 4 * DAY, POINT, 1000
        ),
        old,
    )
    later = engine.issue(ORIGIN + DAY, POINT)
    assert later == pytest.approx(old)
    current = CalibrationCell(
        "selection", ORIGIN + DAY, ORIGIN + 2 * DAY, ORIGIN + 2 * DAY, POINT, 0
    )
    engine.enqueue(current, later)
    with pytest.raises(ValueError, match="one newly issued"):
        engine.enqueue(current, later)
    narrower = engine.issue(ORIGIN + 2 * DAY, POINT)
    assert engine.update_count == 1
    assert narrower[4] < old[4]
    wider = engine.issue(ORIGIN + 4 * DAY, POINT)
    assert engine.update_count == 2
    assert wider[-1] > old[-1]
