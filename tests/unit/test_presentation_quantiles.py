"""Forecast presentations keep the median and a central band."""

from forecast_anything.presentations.forecast import representative_quantiles


def test_central_levels_are_chosen_from_a_dense_grid():
    keys = [f"{q / 100:g}" for q in (1, 5, 10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 99)]
    assert representative_quantiles(keys) == ("0.1", "0.5", "0.9")


def test_few_or_unusual_levels_are_kept_in_order():
    assert representative_quantiles(["0.9", "0.1"]) == ("0.1", "0.9")
    assert representative_quantiles(["0.25", "0.5", "0.75", "0.95"]) == (
        "0.25",
        "0.5",
        "0.95",
    )
    assert representative_quantiles(["median", "0.5"]) == ("0.5",)
