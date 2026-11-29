from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from forecast_anything.uncertainty.history_panels import (
    PANEL_CAP,
    build_grids,
    usable_panels,
)
from forecast_anything.uncertainty.seasonal_panels import seasonal_naive_errors

DAY = 86400
START = int(datetime(2026, 1, 1, tzinfo=UTC).timestamp())


def _series(values, *, lag_available=0):
    """Observations on a daily grid; each value becomes available at its event time."""
    observations = []
    for index, value in enumerate(values):
        event = START + index * DAY
        observations.append((event, value, event + lag_available))
    return observations


def _grid(values, lag_available=0):
    return build_grids({"s": _series(values, lag_available=lag_available)}, DAY)["s"]


def test_panel_matches_the_seasonal_naive_reference_for_the_same_origin():
    rng = np.random.default_rng(0)
    values = list(rng.normal(size=60).cumsum())
    grid = _grid(values)
    as_of = (
        START + 59 * DAY
    )  # every target of origins up to index 59 - horizon is observed
    panels, count = usable_panels([grid], horizon=7, period=7, as_of=as_of, cap=10_000)

    origin_index = 60 - 7 - 1  # last origin whose seven targets are observed by as_of
    origin = datetime.fromtimestamp(START + origin_index * DAY, UTC)
    window_times = [
        datetime.fromtimestamp(START + i * DAY, UTC) for i in range(origin_index + 1)
    ]
    expected = seasonal_naive_errors(
        window_times=window_times,
        window_values=values[: origin_index + 1],
        origin=origin,
        step=timedelta(days=1),
        period=7,
        actuals=values[origin_index + 1 : origin_index + 8],
    )
    assert expected is not None
    matches = np.where(np.all(np.isclose(panels, expected), axis=1))[0]
    assert matches.size >= 1
    assert count >= 1


def test_only_the_most_recent_cap_panels_are_kept():
    grid = _grid(list(np.arange(400, dtype=float)))
    as_of = START + 399 * DAY
    panels, count = usable_panels(
        [grid], horizon=3, period=1, as_of=as_of, cap=PANEL_CAP
    )
    assert panels.shape[0] == PANEL_CAP
    assert count > PANEL_CAP


def test_a_missing_cell_makes_the_panel_unusable_without_imputation():
    values = [float(i) for i in range(40)]
    values[20] = None
    grid = _grid(values)
    panels, _ = usable_panels(
        [grid], horizon=2, period=1, as_of=START + 39 * DAY, cap=10_000
    )
    assert np.all(np.isfinite(panels))
    # origins whose targets or references include index 20 must be absent
    assert panels.shape[0] < 40 - 2


def test_targets_must_mature_by_as_of():
    late = _grid([float(i) for i in range(30)], lag_available=5 * DAY)
    as_of_early = START + 20 * DAY
    panels, count = usable_panels(
        [late], horizon=3, period=1, as_of=as_of_early, cap=10_000
    )
    assert count == 0 and panels.shape[0] == 0


def test_changing_values_after_as_of_changes_neither_panels_nor_their_count():
    rng = np.random.default_rng(3)
    values = list(rng.normal(size=120).cumsum())
    as_of_index = 80
    as_of = START + as_of_index * DAY
    base = usable_panels(
        [_grid(values)], horizon=7, period=7, as_of=as_of, cap=PANEL_CAP
    )

    shifted = list(values)
    for index in range(as_of_index + 1, len(shifted)):
        shifted[index] = shifted[index] * 9.0 - 100.0
    changed = usable_panels(
        [_grid(shifted)], horizon=7, period=7, as_of=as_of, cap=PANEL_CAP
    )

    assert base[1] == changed[1]
    assert np.array_equal(base[0], changed[0], equal_nan=True)


def test_panels_are_ordered_series_by_series_then_lead():
    first = _series([float(i) for i in range(30)])
    second = _series([float(2 * i) for i in range(30)])
    grids = build_grids({"a": first, "b": second}, DAY)
    panels, _ = usable_panels(
        [grids["a"], grids["b"]],
        horizon=2,
        period=1,
        as_of=START + 29 * DAY,
        cap=10_000,
    )
    assert panels.shape[1] == 4
    # series a: lag 1 difference of a unit-slope line is 1; series b is 2.
    assert np.allclose(panels[:, 0], 1.0) and np.allclose(panels[:, 2], 2.0)


def test_grids_reject_observations_off_the_declared_grid():
    with pytest.raises(ValueError):
        build_grids(
            {"s": [(START + 1, 1.0, START + 1)], "t": [(START, 1.0, START)]}, DAY
        )


def test_trajectories_are_unchanged_when_only_values_after_as_of_change():
    from forecast_anything.uncertainty.joint_samples import make_rng, sample_cells

    rng = np.random.default_rng(5)
    values = list(rng.normal(size=120).cumsum())
    as_of = START + 80 * DAY
    levels = np.array(
        [
            0.01,
            0.05,
            0.1,
            0.15,
            0.2,
            0.25,
            0.3,
            0.35,
            0.4,
            0.45,
            0.5,
            0.55,
            0.6,
            0.65,
            0.7,
            0.75,
            0.8,
            0.85,
            0.9,
            0.95,
            0.99,
        ]
    )
    from statistics import NormalDist

    grid = np.array([[NormalDist().inv_cdf(level) for level in levels]] * 7)
    panels_before, _ = usable_panels([_grid(values)], horizon=7, period=7, as_of=as_of)
    shifted = list(values)
    for index in range(81, len(shifted)):
        shifted[index] = shifted[index] + 1000.0
    panels_after, _ = usable_panels([_grid(shifted)], horizon=7, period=7, as_of=as_of)
    before = sample_cells(
        grid, levels, "C3", samples=300, rng=make_rng(1), panels=panels_before
    )
    after = sample_cells(
        grid, levels, "C3", samples=300, rng=make_rng(1), panels=panels_after
    )
    assert np.array_equal(before, after)
