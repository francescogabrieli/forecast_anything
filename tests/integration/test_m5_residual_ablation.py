import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchmarks.m5_covariates import (
    calendar_features,
    completed_weeks,
    external_features,
    price_features,
    read_calendar,
    read_price_history,
)

DAY = timedelta(days=1)


def test_m5_calendar_aligns_snap_and_weekday_to_sales_day(tmp_path):
    csv = tmp_path / "calendar.csv"
    csv.write_text(
        "date,wm_yr_wk,event_name_1,event_name_2,snap_CA,snap_TX,snap_WI\n"
        "2013-12-25,11348,Christmas,NA,1,0,1\n"
        "2013-12-26,11348,NA,NA,0,1,0\n"
    )
    origin = datetime(2013, 12, 25, tzinfo=UTC)
    target = origin + DAY
    calendar = read_calendar(csv, through=target)

    assert list(calendar) == [target]
    assert calendar_features(calendar, origin, target)[:6] == (0, 0, 1, 0, 0, 0)
    assert external_features(calendar, (), origin, target) == (1, 0, 1)


def test_price_features_skip_active_and_future_weeks(tmp_path):
    first = datetime(2013, 12, 22, tzinfo=UTC)
    calendar = {
        first + index * DAY: {"wm_yr_wk": str(index // 7)} for index in range(16)
    }
    csv = tmp_path / "prices.csv"
    csv.write_text(
        "store_id,item_id,wm_yr_wk,sell_price\n"
        "CA_1,item,0,12\n"
        "CA_1,item,1,9\n"
        "CA_1,item,2,1000000\n"
        "TX_1,item,0,4\n"
    )
    universe = {("CA_1", "item"), ("TX_1", "item")}
    weeks = completed_weeks(calendar)
    prices = read_price_history(csv, weeks, universe)

    assert prices == {
        first + 6 * DAY: (8.0, 1.0, 0.0),
        first + 13 * DAY: (9.0, 0.5, 1.0),
    }
    assert price_features(prices, first + 5 * DAY) == (0.0,) * 4
    assert price_features(prices, first + 12 * DAY) == (8.0, 1.0, 0.0, 1.0)
    assert price_features(prices, first + 13 * DAY) == (9.0, 0.5, 1.0, 1.0)


def test_prices_reject_item_store_pairs_outside_sales_universe(tmp_path):
    csv = tmp_path / "prices.csv"
    csv.write_text("store_id,item_id,wm_yr_wk,sell_price\nCA_2,item,0,10\n")
    with pytest.raises(ValueError, match="outside the sales universe"):
        read_price_history(
            csv, {"0": datetime(2013, 12, 22, tzinfo=UTC)}, {("CA_1", "item")}
        )


def test_ridge_assessment_fold_does_not_train_on_overlapping_labels(monkeypatch):
    from benchmarks import residual_ablation
    from forecast_anything.evaluation.residual_correction import TrainingWindow

    monkeypatch.setattr(residual_ablation, "FOLD_SIZE", 2)
    monkeypatch.setattr(residual_ablation, "FOLD_COUNT", 1)
    first = datetime(2013, 1, 1, tzinfo=UTC)
    rows = [
        TrainingWindow(
            "exploration",
            first + i * DAY,
            first + (i + 2) * DAY,
            ((0.0,), (1.0,)),
            (error, error),
        )
        for i, error in enumerate((10.0, 10.0, 10.0, 999.0, 12.0, 12.0))
    ]
    _, losses = residual_ablation._choose_alpha(rows)
    assert list(losses.values()) == [2.0] * len(residual_ablation.ALPHAS)
