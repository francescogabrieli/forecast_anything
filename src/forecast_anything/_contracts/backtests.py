"""Backtest interval coverage and per-origin forecast pages."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AwareDatetime, Field, FiniteFloat, model_validator

from .common import Contract, Identifier

BacktestPartition = Literal["exploration", "selection", "final"]
IntervalCoverageReason = Literal["no_evaluated_origins", "no_interval_quantiles"]
Share = Annotated[float, Field(ge=0, le=1)]


class PartitionIntervalCoverage(Contract):
    """How often the actual value fell inside the model's 0.1-0.9 quantile band."""

    partition: BacktestPartition
    covered_cells: Annotated[int, Field(ge=0, strict=True)]
    interval_cells: Annotated[int, Field(ge=0, strict=True)]
    interval_coverage: Share | None = Field(
        default=None,
        description=(
            "Share of scored cells with an actual inside the model's 0.1 to 0.9 band "
            "(covered_cells / interval_cells). That band is nominally 80%, so compare "
            "the share with 0.8. Null when no scored cell had both quantiles and an "
            "actual; interval_coverage_reason then says why."
        ),
    )
    interval_coverage_reason: IntervalCoverageReason | None = None

    @model_validator(mode="after")
    def validate_counts(self) -> PartitionIntervalCoverage:
        if self.covered_cells > self.interval_cells:
            raise ValueError("covered cells cannot exceed interval cells")
        if self.interval_cells == 0:
            if (
                self.interval_coverage is not None
                or self.interval_coverage_reason is None
            ):
                raise ValueError("empty interval coverage requires a reason")
        elif (
            self.interval_coverage_reason is not None
            or self.interval_coverage != self.covered_cells / self.interval_cells
        ):
            raise ValueError("interval coverage must equal the covered share")
        return self


class BacktestForecastCell(Contract):
    """One scored period of one evaluated origin, as the backtest scored it."""

    timestamp: AwareDatetime
    actual: FiniteFloat | None = None
    model_point: FiniteFloat | None = None
    model_median: FiniteFloat | None = Field(
        default=None, description="The model's 0.5 quantile, when it returned one."
    )
    model_q10: FiniteFloat | None = Field(
        default=None, description="The model's 0.1 quantile, when it returned one."
    )
    model_q90: FiniteFloat | None = Field(
        default=None, description="The model's 0.9 quantile, when it returned one."
    )
    baseline_point: FiniteFloat | None = None
    interval_covered: bool | None = Field(
        default=None,
        description=(
            "True when q10 <= actual <= q90. Null when the actual or either "
            "quantile is missing, so the cell is outside the coverage count."
        ),
    )


class BacktestForecastOrigin(Contract):
    ordinal: Annotated[int, Field(ge=0, strict=True)]
    partition: BacktestPartition
    run_id: Identifier
    # The last period the forecast saw. It is issued once that period is
    # published, and scoring starts after any periods that had begun by then.
    last_observed: AwareDatetime
    issuance_time: AwareDatetime
    target_start: AwareDatetime
    target_end: AwareDatetime
    cells: Annotated[tuple[BacktestForecastCell, ...], Field(max_length=366)]


class BacktestForecastPage(Contract):
    """A bounded page of evaluated origins, in ordinal order.

    ``offset`` and ``origin_count`` count evaluated origins matching
    ``partition``; a page holds at most ``limit`` origins and about 80 cells.
    """

    backtest_id: Identifier
    partition: BacktestPartition | None = None
    origin_count: Annotated[int, Field(ge=0, strict=True)]
    origins: Annotated[tuple[BacktestForecastOrigin, ...], Field(max_length=50)]
    offset: Annotated[int, Field(ge=0, strict=True)]
    limit: Annotated[int, Field(ge=1, le=10, strict=True)]
    next_offset: Annotated[int, Field(ge=0, strict=True)] | None = None
