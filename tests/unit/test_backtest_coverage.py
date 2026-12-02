"""Interval coverage arithmetic over scored cells of evaluated origins."""

from datetime import UTC, datetime, timedelta

import pytest

from forecast_anything.backtesting.contracts import OriginOutcome
from forecast_anything.backtesting.coverage import (
    PAGE_CELL_BUDGET,
    actuals_index,
    forecast_origins,
    interval_coverage_by_partition,
    partition_interval_coverage,
    scored_cells,
)
from forecast_anything.contracts import (
    BacktestForecastCell,
    BacktestForecastOrigin,
    BacktestForecastPage,
    DomainError,
    ForecastResult,
    Observation,
    PartitionIntervalCoverage,
    RunRecord,
)
from forecast_anything.temporal import freeze

DAY = timedelta(days=1)
START = datetime(2026, 1, 1, tzinfo=UTC)
STAMPS = tuple(START + DAY * index for index in range(6))


def forecast(
    *,
    values=None,
    quantiles=None,
    stamps=STAMPS,
    provider_id="model",
    series=("sales",),
):
    matrix = (tuple(values if values is not None else (10.0,) * len(stamps)),)
    return ForecastResult(
        provider_id=provider_id,
        provider_revision="1",
        series_ids=series,
        timestamps=stamps,
        units=("count",),
        point=matrix,
        quantiles=quantiles,
        paths=None,
        sample_group_id=None,
        assumptions=(),
    )


def band(low, high):
    count, middle = len(STAMPS), (low + high) / 2
    return {
        "0.1": ((low,) * count,),
        "0.5": ((middle,) * count,),
        "0.9": ((high,) * count,),
    }


def run_for(model, *, with_baseline=True):
    results = {"model": model}
    if with_baseline:
        results["baseline"] = forecast(
            provider_id="seasonal_naive",
            values=(9.0,) * len(model.timestamps),
            stamps=model.timestamps,
        )
    return RunRecord(
        run_id="run-1",
        graph_id="graph",
        graph_version=1,
        as_of=START,
        snapshot_ids=(),
        requested_provider={},
        actual_provider={},
        state="completed",
        results=results,
        evidence_ids=(),
        scenario_id=None,
        parent_run_id=None,
    )


def origin(
    ordinal=0,
    partition="final",
    *,
    start=STAMPS[0],
    end=STAMPS[-1],
    status="evaluated",
):
    evaluated = status == "evaluated"
    return OriginOutcome(
        ordinal=ordinal,
        partition=partition,
        nominal_origin=start - 2 * DAY,
        issuance_time=start - DAY,
        target_start=start,
        target_end=end,
        backtest_id="backtest",
        plan_id="plan",
        status=status,
        reason_code=None if evaluated else "missing_history",
        run_id="run-1",
        evaluation_id="evaluation-1" if evaluated else None,
        matched_count=len(STAMPS) if evaluated else 0,
        model_mae=1.0 if evaluated else None,
        baseline_mae=2.0 if evaluated else None,
    )


def actuals(values):
    return {
        ("sales", stamp): value for stamp, value in zip(STAMPS, values, strict=True)
    }


def test_inside_outside_and_boundary_values_are_counted_inclusively():
    # Band is [10, 20] everywhere. Index 3 equals q0.1 and index 4 equals q0.9.
    model = forecast(quantiles=band(10.0, 20.0))
    cells = scored_cells(run_for(model), origin(), actuals([15, 9, 21, 10, 20, 25]))
    assert [cell.interval_covered for cell in cells] == [
        True,
        False,
        False,
        True,
        True,
        False,
    ]
    coverage = partition_interval_coverage("final", [cells])
    assert (coverage.covered_cells, coverage.interval_cells) == (3, 6)
    assert coverage.interval_coverage == pytest.approx(0.5)
    assert coverage.interval_coverage_reason is None


def test_only_cells_inside_the_origin_window_are_counted():
    # A public-series run keeps periods that had started at issuance, outside
    # the scored window. They must not enter the coverage count.
    model = forecast(quantiles=band(10.0, 20.0))
    window = origin(start=STAMPS[2], end=STAMPS[3])
    cells = scored_cells(run_for(model), window, actuals([99, 99, 15, 99, 99, 99]))
    assert [cell.timestamp for cell in cells] == list(STAMPS[2:4])
    assert [cell.interval_covered for cell in cells] == [True, False]
    coverage = partition_interval_coverage("final", [cells])
    assert (coverage.covered_cells, coverage.interval_cells) == (1, 2)


def test_missing_actual_is_excluded_from_the_denominator():
    model = forecast(quantiles=band(10.0, 20.0))
    values = [15, None, 15, 15, 15, 15]
    cells = scored_cells(run_for(model), origin(), actuals(values))
    assert cells[1].interval_covered is None
    coverage = partition_interval_coverage("final", [cells])
    assert (coverage.covered_cells, coverage.interval_cells) == (5, 5)
    assert coverage.interval_coverage == 1.0


def test_model_without_interval_quantiles_gives_null_with_reason():
    median_only = {"0.5": ((15.0,) * len(STAMPS),)}
    cells = scored_cells(
        run_for(forecast(quantiles=median_only)), origin(), actuals([15] * 6)
    )
    assert all(cell.interval_covered is None for cell in cells)
    assert cells[0].model_median == 15.0
    coverage = partition_interval_coverage("final", [cells])
    assert coverage.interval_coverage is None
    assert coverage.interval_coverage_reason == "no_interval_quantiles"
    assert (coverage.covered_cells, coverage.interval_cells) == (0, 0)


def test_point_only_model_gives_null_with_reason():
    cells = scored_cells(run_for(forecast()), origin(), actuals([15] * 6))
    assert {cell.model_q10 for cell in cells} == {None}
    assert {cell.model_median for cell in cells} == {None}
    assert {cell.model_point for cell in cells} == {10.0}
    assert partition_interval_coverage("final", [cells]).interval_coverage is None


def test_partition_without_evaluated_origins_gives_reason():
    coverage = interval_coverage_by_partition(
        [origin(0, "exploration", status="excluded")], {}
    )
    assert [item.partition for item in coverage] == [
        "exploration",
        "selection",
        "final",
    ]
    assert all(item.interval_coverage is None for item in coverage)
    assert coverage[0].interval_coverage_reason == "no_evaluated_origins"


def test_partitions_aggregate_their_own_evaluated_origins():
    model = forecast(quantiles=band(10.0, 20.0))
    cells = scored_cells(run_for(model), origin(), actuals([15, 9, 21, 10, 20, 25]))
    exploration = origin(0, "exploration")
    final = origin(1, "final")
    coverage = interval_coverage_by_partition(
        [exploration, final, origin(2, "selection", status="excluded")],
        {0: cells, 1: cells},
    )
    by_partition = {item.partition: item for item in coverage}
    assert by_partition["exploration"].interval_cells == 6
    assert by_partition["selection"].interval_coverage_reason == "no_evaluated_origins"
    assert by_partition["final"].covered_cells == 3


def test_scored_cells_reject_a_run_without_its_baseline():
    run = run_for(forecast(quantiles=band(10.0, 20.0)), with_baseline=False)
    with pytest.raises(DomainError) as error:
        scored_cells(run, origin(), actuals([15] * 6))
    assert error.value.code == "corrupt_backtest_run"


def test_contract_rejects_inconsistent_interval_counts():
    with pytest.raises(ValueError):
        PartitionIntervalCoverage(
            partition="final", covered_cells=3, interval_cells=2, interval_coverage=1.5
        )
    with pytest.raises(ValueError):
        PartitionIntervalCoverage(
            partition="final", covered_cells=0, interval_cells=0, interval_coverage=None
        )
    with pytest.raises(ValueError):
        PartitionIntervalCoverage(
            partition="final",
            covered_cells=1,
            interval_cells=2,
            interval_coverage=0.25,
        )


def test_actuals_follow_the_snapshot_availability_rule():
    # The second value was published after the snapshot's as_of, so it is unknown.
    observations = (
        Observation(
            series_id="sales",
            event_time=STAMPS[0],
            available_at=START,
            revision="a",
            value=4.0,
            unit="count",
        ),
        Observation(
            series_id="sales",
            event_time=STAMPS[1],
            available_at=START + DAY * 5,
            revision="a",
            value=5.0,
            unit="count",
        ),
    )
    snapshot = freeze(observations, START + DAY * 2)
    assert actuals_index(snapshot) == {("sales", STAMPS[0]): 4.0}


def _cell(timestamp, *, inside=True):
    return BacktestForecastCell(
        timestamp=timestamp, actual=1.0, interval_covered=inside
    )


def test_pages_respect_the_cell_budget_and_always_advance():
    width = PAGE_CELL_BUDGET // 2 + 1
    origins = tuple(origin(index, start=START, end=START + DAY) for index in range(3))
    cells = {
        item.ordinal: tuple(_cell(START + DAY * k) for k in range(width))
        for item in origins
    }

    def cells_for(item):
        return cells[item.ordinal]

    first, next_offset = forecast_origins(
        origins, offset=0, limit=10, cells_for=cells_for
    )
    assert [item.ordinal for item in first] == [0]
    assert next_offset == 1
    second, next_offset = forecast_origins(
        origins, offset=next_offset, limit=1, cells_for=cells_for
    )
    assert [item.ordinal for item in second] == [1]
    assert next_offset == 2
    last, next_offset = forecast_origins(
        origins, offset=2, limit=10, cells_for=cells_for
    )
    assert [item.ordinal for item in last] == [2]
    assert next_offset is None
    beyond, next_offset = forecast_origins(
        origins, offset=9, limit=10, cells_for=cells_for
    )
    assert beyond == () and next_offset is None


def test_a_page_includes_several_small_origins_up_to_the_limit():
    origins = tuple(origin(index, start=START, end=START + DAY) for index in range(4))
    cells = tuple(_cell(START + DAY * k) for k in range(2))
    page, next_offset = forecast_origins(
        origins, offset=0, limit=3, cells_for=lambda item: cells
    )
    assert [item.ordinal for item in page] == [0, 1, 2]
    assert next_offset == 3


def test_worst_case_page_fits_the_mcp_result_bound():
    # Full-precision values; the MCP result carries the JSON text and a structured copy.
    value = 1234.5678901234567

    def full_cell(index):
        return BacktestForecastCell(
            timestamp=START + DAY * index,
            actual=value,
            model_point=value * 1.0000001,
            model_median=value * 1.0000002,
            model_q10=value * 0.9312345678901,
            model_q90=value * 1.0712345678901,
            baseline_point=value * 0.9876543210987,
            interval_covered=True,
        )

    origins = tuple(
        BacktestForecastOrigin(
            ordinal=ordinal,
            partition="final",
            run_id="r" * 64,
            last_observed=START - DAY * 2,
            issuance_time=START,
            target_start=START + DAY,
            target_end=START + DAY * 8,
            cells=tuple(full_cell(index) for index in range(PAGE_CELL_BUDGET // 10)),
        )
        for ordinal in range(10)
    )
    page = BacktestForecastPage(
        backtest_id="b" * 64,
        partition="final",
        origin_count=50,
        origins=origins,
        offset=0,
        limit=10,
        next_offset=10,
    )
    assert len(page.model_dump_json().encode()) * 2 < 64 * 1024
