from datetime import UTC, datetime, timedelta
from math import erf, sqrt

import numpy as np
import pytest

from forecast_anything.contracts import DomainError
from forecast_anything.uncertainty.joint_marginals import (
    inverse_cdf,
    median_of,
    monotone_grid,
)
from forecast_anything.uncertainty.joint_samples import (
    MIN_PANELS,
    make_rng,
    sample_cells,
)
from forecast_anything.uncertainty.seasonal_panels import (
    seasonal_naive_errors,
)

LEVELS = np.array(
    [
        0.01,
        0.05,
        0.10,
        0.15,
        0.20,
        0.25,
        0.30,
        0.35,
        0.40,
        0.45,
        0.50,
        0.55,
        0.60,
        0.65,
        0.70,
        0.75,
        0.80,
        0.85,
        0.90,
        0.95,
        0.99,
    ]
)


def _normal_grid(means, sigma=1.0):
    from statistics import NormalDist

    dist = NormalDist()
    quantiles = np.array([dist.inv_cdf(level) for level in LEVELS])
    return np.array([[mean + sigma * q for q in quantiles] for mean in means])


def _panels_correlated(rho, panels, rng):
    base = rng.standard_normal((panels, 2))
    return np.column_stack(
        [base[:, 0], rho * base[:, 0] + sqrt(1 - rho**2) * base[:, 1]]
    )


def test_marginal_medians_reproduce_the_starting_quantiles_within_monte_carlo_error():
    grid = _normal_grid([10.0, -3.0, 0.5])
    panels = make_rng(7, 1).standard_normal((60, 3))
    samples = sample_cells(
        grid, LEVELS, "C2", samples=10000, rng=make_rng(11), panels=panels
    )

    centers = np.median(samples, axis=0)
    width = np.quantile(samples, 0.9, axis=0) - np.quantile(samples, 0.1, axis=0)
    assert np.all(np.abs(centers - median_of(LEVELS, grid)) < 0.05 * width)


def test_schaake_marginals_keep_the_starting_median():
    grid = _normal_grid([4.0, 4.0])
    panels = make_rng(3, 2).standard_normal((40, 2))
    samples = sample_cells(
        grid, LEVELS, "C3", samples=10000, rng=make_rng(5), panels=panels
    )
    assert abs(float(np.median(samples[:, 0])) - 4.0) < 0.05


def test_known_positive_dependence_widens_the_total_relative_to_independence():
    rho = 0.9
    grid = _normal_grid([0.0, 0.0])
    panels = _panels_correlated(rho, 400, make_rng(21))
    joint = sample_cells(
        grid, LEVELS, "C2", samples=5000, rng=make_rng(1), panels=panels
    )
    independent = inverse_cdf(
        LEVELS,
        monotone_grid(grid),
        make_rng(1).random((5000, 2)),
    )
    # The declared shrinkage halves the estimated off-diagonal correlation, so the
    # total variance is clearly above independence but below the full-dependence value.
    assert np.var(joint.sum(axis=1)) > 1.3 * np.var(independent.sum(axis=1))


def test_null_dependence_gives_the_same_total_variance_as_independence():
    grid = _normal_grid([0.0, 0.0])
    panels = make_rng(31).standard_normal((400, 2))
    joint = sample_cells(
        grid, LEVELS, "C2", samples=8000, rng=make_rng(2), panels=panels
    )
    independent = inverse_cdf(
        LEVELS, monotone_grid(grid), make_rng(2).random((8000, 2))
    )
    ratio = np.var(joint.sum(axis=1)) / np.var(independent.sum(axis=1))
    assert 0.85 < ratio < 1.15


def test_insufficient_support_is_an_explicit_error_never_independence():
    grid = _normal_grid([0.0])
    panels = make_rng(41).standard_normal((MIN_PANELS - 1, 1))
    with pytest.raises(DomainError) as error:
        sample_cells(grid, LEVELS, "C1", samples=100, rng=make_rng(1), panels=panels)
    assert error.value.code == "insufficient_joint_support"
    assert error.value.details["available_panels"] == MIN_PANELS - 1


def test_missing_support_is_insufficient_too():
    with pytest.raises(DomainError) as error:
        sample_cells(
            _normal_grid([0.0]), LEVELS, "C2", samples=10, rng=make_rng(1), panels=None
        )
    assert error.value.code == "insufficient_joint_support"


def test_samples_are_deterministic_and_independent_of_panel_order():
    grid = _normal_grid([0.0, 1.0, 2.0])
    panels = make_rng(51).standard_normal((30, 3))
    shuffled = panels[np.random.default_rng(0).permutation(30)]
    for candidate in ("C1", "C2", "C3"):
        first = sample_cells(
            grid, LEVELS, candidate, samples=500, rng=make_rng(9), panels=panels
        )
        again = sample_cells(
            grid, LEVELS, candidate, samples=500, rng=make_rng(9), panels=shuffled
        )
        assert np.array_equal(first, again), candidate


def test_copula_samples_keep_their_prefix_when_more_samples_are_requested():
    grid = _normal_grid([0.0, 0.0, 0.0])
    panels = make_rng(61).standard_normal((50, 3))
    short = sample_cells(
        grid, LEVELS, "C2", samples=100, rng=make_rng(4), panels=panels
    )
    long = sample_cells(
        grid, LEVELS, "C2", samples=1000, rng=make_rng(4), panels=panels
    )
    assert np.array_equal(short, long[:100])


def test_samples_never_leave_the_outermost_declared_quantiles():
    grid = _normal_grid([0.0])
    panels = make_rng(71).standard_normal((30, 1))
    samples = sample_cells(
        grid, LEVELS, "C3", samples=4000, rng=make_rng(8), panels=panels
    )
    assert samples.min() >= grid[0, 0] - 1e-12
    assert samples.max() <= grid[0, -1] + 1e-12


def test_seasonal_naive_errors_use_only_references_observed_by_the_origin():
    origin = datetime(2026, 1, 8, tzinfo=UTC)
    step = timedelta(days=1)
    window_times = [origin - step * k for k in range(27, -1, -1)]
    window_values = [float(index) for index in range(28)]
    actuals = [100.0 + lead for lead in range(14)]

    errors = seasonal_naive_errors(
        window_times=window_times,
        window_values=window_values,
        origin=origin,
        step=step,
        period=7,
        actuals=actuals,
    )

    assert errors is not None and errors.shape == (14,)
    # lead 1 references origin - 6 days (lag 7); its value is 27 - 6 = 21.
    assert errors[0] == pytest.approx(actuals[0] - window_values[21])
    missing = seasonal_naive_errors(
        window_times=window_times[:10],
        window_values=window_values[:10],
        origin=origin,
        step=step,
        period=7,
        actuals=actuals,
    )
    assert missing is None


def test_standard_normal_helper_matches_the_error_function_reference():
    # Guards the copula's normal CDF against a silent change of convention.
    from forecast_anything.uncertainty.joint_dependence import normal_cdf

    value = float(normal_cdf(np.array([0.7]))[0])
    assert value == pytest.approx(0.5 * (1 + erf(0.7 / sqrt(2))))


def test_naive_timezone_free_timestamps_are_not_accepted_by_the_error_helper():
    with pytest.raises(TypeError):
        seasonal_naive_errors(
            window_times=[datetime(2026, 1, 1)],
            window_values=[1.0],
            origin=datetime(2026, 1, 1, tzinfo=UTC),
            step=timedelta(days=1),
            period=1,
            actuals=[1.0],
        )
