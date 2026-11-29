import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchmarks.phase1b_gift import gift_development_files, gift_rows
from benchmarks.phase1b_prepare import (
    _cutoff,
    _gift_path,
    _prepare_m5,
    aggregate_m5_groups,
    select_m4_daily_ids,
)
from benchmarks.prepare import digest


def test_m5_hierarchy_aggregates_only_declared_state_store_category_groups():
    rows = [
        {
            "item_id": "a",
            "state_id": "CA",
            "store_id": "CA_1",
            "cat_id": "FOODS",
            "dept_id": "FOODS_1",
            "d_1": "2",
            "d_2": "3",
        },
        {
            "item_id": "b",
            "state_id": "CA",
            "store_id": "CA_2",
            "cat_id": "FOODS",
            "dept_id": "FOODS_1",
            "d_1": "5",
            "d_2": "7",
        },
        {
            "item_id": "c",
            "state_id": "TX",
            "store_id": "TX_1",
            "cat_id": "HOBBIES",
            "dept_id": "HOBBIES_1",
            "d_1": "11",
            "d_2": "13",
        },
    ]

    series = aggregate_m5_groups(rows)

    assert series["m5:total"] == [18, 23]
    assert series["m5:state:CA"] == [7, 10]
    assert series["m5:store:CA_2"] == [5, 7]
    assert series["m5:category:FOODS"] == [7, 10]
    assert series["m5:department:HOBBIES_1"] == [11, 13]
    assert series["m5:state_category:TX:HOBBIES"] == [11, 13]


def test_m5_preparation_uses_declared_source_directory(tmp_path):
    source = tmp_path / "data"
    m5 = source / "m5"
    m5.mkdir(parents=True)
    calendar = m5 / "calendar.csv"
    sales = m5 / "sales_train_validation.csv"
    prices = m5 / "sell_prices.csv"
    calendar.write_text("d,date\nd_1,2020-01-01\nd_2,2020-01-02\nd_3,2020-01-03\n")
    sales.write_text(
        "item_id,dept_id,cat_id,store_id,state_id,d_1,d_2\n"
        "item,FOODS_1,FOODS,CA_1,CA,2,3\n"
    )
    prices.write_text("store_id,item_id,wm_yr_wk,sell_price\nCA_1,item,12001,1.0\n")
    config = {
        "unit": "items",
        "source": {
            "directory": "m5",
            "calendar_sha256": digest(calendar),
            "sales_train_validation_sha256": digest(sales),
            "sell_prices_sha256": digest(prices),
        },
    }

    rows, metadata = _prepare_m5(
        source,
        config,
        cutoff=datetime(2020, 1, 3, tzinfo=UTC),
    )

    assert metadata["source_files_used"] == [
        "calendar.csv",
        "sales_train_validation.csv",
    ]
    assert metadata["source_files_verified"][-1] == "sell_prices.csv"
    assert len(rows) == 12
    total = [row["value"] for row in rows if row["series_id"] == "m5:total"]
    assert total == [2, 3]
    assert {row["series_id"] for row in rows} == {
        "m5:total",
        "m5:state:CA",
        "m5:store:CA_1",
        "m5:category:FOODS",
        "m5:department:FOODS_1",
        "m5:state_category:CA:FOODS",
    }


def test_m5_calendar_stage_never_aggregates_observation_values(tmp_path):
    source = tmp_path / "data"
    m5 = source / "m5"
    m5.mkdir(parents=True)
    calendar = m5 / "calendar.csv"
    sales = m5 / "sales_train_validation.csv"
    prices = m5 / "sell_prices.csv"
    calendar.write_text("d,date\nd_1,2020-01-01\nd_2,2020-01-02\n")
    sales.write_text(
        "item_id,dept_id,cat_id,store_id,state_id,d_1,d_2\n"
        "item,FOODS_1,FOODS,CA_1,CA,not-a-number,also-not-a-number\n"
    )
    prices.write_text("store_id,item_id,wm_yr_wk,sell_price\nCA_1,item,12001,1.0\n")
    config = {
        "unit": "items",
        "source": {
            "directory": "m5",
            "calendar_sha256": digest(calendar),
            "sales_train_validation_sha256": digest(sales),
            "sell_prices_sha256": digest(prices),
        },
    }

    rows, _ = _prepare_m5(source, config, calendar_only=True)

    assert rows
    assert all(row["value"] == "" for row in rows)


def test_m4_daily_ids_are_sorted_before_deterministic_selection():
    metadata = [
        {"M4id": f"D{index}", "Frequency": "1", "SP": "Daily"}
        for index in (3, 11, 2, 1, 10)
    ] + [{"M4id": "H1", "Frequency": "hourly", "SP": "Hourly"}]

    selected = select_m4_daily_ids(metadata, 4)

    assert selected == ("D1", "D10", "D11", "D2")


def test_gift_development_file_discovery_never_returns_holdout_names(tmp_path):
    for name in (
        "hospital",
        "car_parts_with_missing",
        "m4_hourly",
        "solar",
        "jena_weather",
    ):
        (tmp_path / f"{name}.arrow").touch()

    found = gift_development_files(tmp_path)

    assert set(found) == {"hospital", "car_parts_with_missing", "m4_hourly"}
    assert not ({"solar", "jena_weather", "saugeenday", "us_births"} & set(found))


def test_phase1b_uses_compare_timestral_development_cache(tmp_path):
    source_directory = tmp_path / ".local" / "data"

    assert _gift_path(source_directory, "m4_hourly.arrow") == (
        tmp_path / ".local" / "gift-eval" / "m4_hourly.arrow"
    )


def test_value_cutoff_uses_only_matured_development_and_selection_origins():
    split = {
        "datasets": {
            "sample": {
                "series": {
                    "x": {
                        "origins": {
                            "exploration": ["2020-01-01T00:00:00+00:00"],
                            "selection": ["2020-01-08T00:00:00+00:00"],
                            "final": ["2020-03-01T00:00:00+00:00"],
                        }
                    }
                }
            }
        }
    }

    cutoff = _cutoff(split, "sample", "x", {"frequency": "1d", "horizon": 2})

    assert cutoff == datetime(2020, 1, 10, tzinfo=UTC)
    # Only the guarded V1 holdout runner asks for final targets.
    final = _cutoff(
        split,
        "sample",
        "x",
        {"frequency": "1d", "horizon": 2},
        ("exploration", "selection", "final"),
    )
    assert final == datetime(2020, 3, 3, tzinfo=UTC)


def test_gift_calendar_stage_does_not_materialize_target_values(tmp_path):
    pa = pytest.importorskip("pyarrow")
    source = tmp_path / "gift.arrow"
    table = pa.table(
        {
            "item_id": ["sample"],
            "target": pa.array([[1.0, 2.0, float("nan")]], type=pa.list_(pa.float64())),
        }
    )
    with (
        pa.OSFile(str(source), "wb") as sink,
        pa.ipc.new_stream(sink, table.schema) as writer,
    ):
        writer.write_table(table)
    config = {
        "sha256": digest(source),
        "frequency": "1d",
        "series_per_dataset": 1,
    }

    calendar, _ = gift_rows(source, "gift", config, calendar_only=True)
    values, _ = gift_rows(
        source,
        "gift",
        config,
        cutoffs={"gift:sample:0": datetime(2000, 1, 2, tzinfo=UTC)},
    )

    assert [row["value"] for row in calendar] == ["", "", ""]
    assert [row["value"] for row in values] == [1.0, 2.0, ""]
