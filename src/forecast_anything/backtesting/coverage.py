"""Scored cells of evaluated origins and their 0.1-0.9 interval coverage.

Pure projections over stored runs and the frozen actuals snapshot. The same
cells feed the coverage counts and the per-origin forecast page, so a count
can always be reproduced from the page it cites.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from ..contracts import (
    BacktestForecastCell,
    BacktestForecastOrigin,
    BacktestPartition,
    DomainError,
    Matrix,
    PartitionIntervalCoverage,
    RunRecord,
    Snapshot,
)
from ..temporal import freeze
from .contracts import BacktestReport, OriginOutcome
from .scoring_window import scored_run

if TYPE_CHECKING:
    from ..store import Ledger

# Keeps one page of origins well inside the 64 KiB MCP result bound.
PAGE_CELL_BUDGET = 80
PARTITION_ORDER: tuple[BacktestPartition, ...] = ("exploration", "selection", "final")

Actuals = Mapping[tuple[str, datetime], float]


def actuals_index(snapshot: Snapshot) -> Actuals:
    """Latest available actual per series and period, selected as evaluation does."""
    available = freeze(snapshot.observations, snapshot.as_of)
    return {
        (row.series_id, row.event_time.astimezone(UTC)): row.value
        for row in available.observations
        if row.value is not None
    }


def _level(label: str) -> float | None:
    try:
        return float(label)
    except ValueError:
        return None


def _quantile(quantiles: dict[str, Matrix] | None, level: float) -> Matrix | None:
    for label, matrix in (quantiles or {}).items():
        value = _level(label)
        if value is not None and abs(value - level) < 1e-12:
            return matrix
    return None


def _at(matrix: Matrix | None, column: int) -> float | None:
    return None if matrix is None else matrix[0][column]


def scored_cells(
    run: RunRecord, origin: OriginOutcome, actuals: Actuals
) -> tuple[BacktestForecastCell, ...]:
    """The periods an origin scored: targets inside its window, one series.

    Skipped public-series periods are trimmed before this point, so they never
    appear here, even though the stored run still records them.
    """
    scored = scored_run(run, origin.target_start, origin.target_end)
    model, baseline = scored.results.get("model"), scored.results.get("baseline")
    if (
        model is None
        or baseline is None
        or len(model.series_ids) != 1
        or baseline.series_ids != model.series_ids
        or baseline.timestamps != model.timestamps
    ):
        raise DomainError("corrupt_backtest_run", {"run_id": run.run_id})
    series = model.series_ids[0]
    low = _quantile(model.quantiles, 0.1)
    high = _quantile(model.quantiles, 0.9)
    median = _quantile(model.quantiles, 0.5)
    cells = []
    for column, stamp in enumerate(model.timestamps):
        period = stamp.astimezone(UTC)
        actual = actuals.get((series, period))
        lower, upper = _at(low, column), _at(high, column)
        covered = (
            None
            if actual is None or lower is None or upper is None
            else lower <= actual <= upper
        )
        cells.append(
            BacktestForecastCell(
                timestamp=period,
                actual=actual,
                model_point=_at(model.point, column),
                model_median=_at(median, column),
                model_q10=lower,
                model_q90=upper,
                baseline_point=_at(baseline.point, column),
                interval_covered=covered,
            )
        )
    return tuple(cells)


def partition_interval_coverage(
    partition: BacktestPartition,
    cell_groups: Iterable[tuple[BacktestForecastCell, ...]],
) -> PartitionIntervalCoverage:
    groups = tuple(cell_groups)
    if not groups:
        return PartitionIntervalCoverage(
            partition=partition,
            covered_cells=0,
            interval_cells=0,
            interval_coverage_reason="no_evaluated_origins",
        )
    flags = [
        cell.interval_covered
        for group in groups
        for cell in group
        if cell.interval_covered is not None
    ]
    if not flags:
        return PartitionIntervalCoverage(
            partition=partition,
            covered_cells=0,
            interval_cells=0,
            interval_coverage_reason="no_interval_quantiles",
        )
    covered = sum(flags)
    return PartitionIntervalCoverage(
        partition=partition,
        covered_cells=covered,
        interval_cells=len(flags),
        interval_coverage=covered / len(flags),
    )


def interval_coverage_by_partition(
    origins: Iterable[OriginOutcome],
    cells: Mapping[int, tuple[BacktestForecastCell, ...]],
) -> tuple[PartitionIntervalCoverage, ...]:
    """One entry per partition, in protocol order, over evaluated origins only."""
    evaluated = tuple(item for item in origins if item.status == "evaluated")
    return tuple(
        partition_interval_coverage(
            partition,
            (cells[item.ordinal] for item in evaluated if item.partition == partition),
        )
        for partition in PARTITION_ORDER
    )


def scored_cells_reader(
    ledger: Ledger, report: BacktestReport
) -> Callable[[OriginOutcome], tuple[BacktestForecastCell, ...]]:
    """Read each origin's stored run against the report's frozen actuals once."""
    actuals = actuals_index(ledger.get_snapshot(report.actuals_snapshot_id))

    def read(origin: OriginOutcome) -> tuple[BacktestForecastCell, ...]:
        if origin.run_id is None:
            raise DomainError("corrupt_backtest_run", {"ordinal": origin.ordinal})
        return scored_cells(ledger.get_run(origin.run_id), origin, actuals)

    return read


def forecast_origins(
    origins: tuple[OriginOutcome, ...],
    *,
    offset: int,
    limit: int,
    cells_for: Callable[[OriginOutcome], tuple[BacktestForecastCell, ...]],
) -> tuple[tuple[BacktestForecastOrigin, ...], int | None]:
    """One bounded page of evaluated origins, plus the offset of the next page.

    The first origin of a page is always included, so every origin is reachable.
    """
    selected: list[BacktestForecastOrigin] = []
    used, index = 0, offset
    while index < len(origins) and len(selected) < limit:
        origin = origins[index]
        if origin.run_id is None:
            raise DomainError("corrupt_backtest_run", {"ordinal": origin.ordinal})
        cells = cells_for(origin)
        if selected and used + len(cells) > PAGE_CELL_BUDGET:
            break
        selected.append(
            BacktestForecastOrigin(
                ordinal=origin.ordinal,
                partition=origin.partition,
                run_id=origin.run_id,
                last_observed=origin.nominal_origin,
                issuance_time=origin.issuance_time,
                target_start=origin.target_start,
                target_end=origin.target_end,
                cells=cells,
            )
        )
        used += len(cells)
        index += 1
    return tuple(selected), (index if index < len(origins) else None)
