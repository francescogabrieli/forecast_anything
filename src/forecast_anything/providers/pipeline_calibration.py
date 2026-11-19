"""CQR and delayed ACI over causally corrected pipeline backtests."""

from datetime import UTC, datetime
from statistics import fmean

import numpy as np

from ..contracts import DomainError, ForecastResult
from ..evaluation.conformal import (
    ANCHORS,
    AdaptiveCQR,
    CalibrationCell,
    QuantileGrid,
    cqr_offsets,
    fit_scores,
    quantile_crps,
)

MIN_MATURE_CALIBRATION_CELLS = 10


def _anchor_values(
    forecast: ForecastResult, series_index: int, lead: int
) -> np.ndarray:
    if forecast.quantiles is None or len(forecast.quantiles) < 2:
        raise DomainError("pipeline_quantiles_required", {})
    source = {float(level): matrix for level, matrix in forecast.quantiles.items()}
    levels = sorted(source)
    values = np.asarray(
        [source[level][series_index][lead] for level in levels], dtype=np.float64
    )
    return np.interp(ANCHORS, levels, values, left=values[0], right=values[-1])


def _initial_scores(
    grid: QuantileGrid, rows: list[tuple[CalibrationCell, np.ndarray]], cutoff: datetime
) -> np.ndarray:
    cells = [
        cell
        for cell, _ in rows
        if cell.split == "exploration" and cell.available_at <= cutoff
    ]
    if len(cells) < MIN_MATURE_CALIBRATION_CELLS:
        raise DomainError(
            "pipeline_calibration_history_insufficient",
            {"required_mature_cells": MIN_MATURE_CALIBRATION_CELLS},
        )
    try:
        scores = fit_scores(grid, cells, cutoff)
        cqr_offsets(scores)
    except ValueError as error:
        raise DomainError(
            "pipeline_calibration_history_insufficient",
            {"required_mature_cells": 10},
        ) from error
    return scores


def development_quantile_crps(
    history: dict[tuple[int, int], list[tuple[CalibrationCell, np.ndarray]]],
    *,
    method: str | None = None,
    gamma: float = 0.01,
    max_target: datetime | None = None,
) -> float | None:
    """Score raw or causally calibrated quantiles on exploration cells.

    Only cells whose target is at or before max_target are scored. Selection
    cells never enter the choice, so they cannot influence it.
    """
    if method not in {None, "aci", "cqr"}:
        raise ValueError("calibration method must be aci, cqr, or None")
    grid = QuantileGrid(ANCHORS)
    losses = []
    for rows in history.values():
        engine = None
        for cell, values in sorted(rows, key=lambda item: item[0].origin):
            if cell.split != "exploration":
                continue
            if max_target is not None and cell.target > max_target:
                continue
            scored = values
            if method is not None:
                try:
                    initial = _initial_scores(grid, rows, cell.origin)
                except DomainError:
                    continue
                if method == "cqr":
                    scored = grid.adjust(values, cqr_offsets(initial))
                else:
                    if engine is None:
                        engine = AdaptiveCQR(grid, initial, gamma=gamma)
                    scored = engine.issue(cell.origin, values)
                    engine.enqueue(cell, scored)
            losses.append(
                float(quantile_crps(ANCHORS, scored, cell.actual)) / cell.scale
            )
    return fmean(losses) if losses else None


def calibrate_forecast(
    forecast: ForecastResult,
    history: dict[tuple[int, int], list[tuple[CalibrationCell, np.ndarray]]],
    *,
    method: str,
    gamma: float,
    origin: datetime,
) -> ForecastResult:
    """Calibrate corrected output; all ACI updates are delayed until available."""
    if method not in {"aci", "cqr"}:
        raise ValueError("calibration method must be aci or cqr")
    if forecast.quantiles is None:
        raise DomainError("pipeline_quantiles_required", {})
    origin = origin.astimezone(UTC)
    grid = QuantileGrid(ANCHORS)
    source_levels = sorted((float(level), level) for level in forecast.quantiles)
    output: dict[str, list] = {level: [] for _, level in source_levels}
    calibrated_cells = 0
    uncalibrated_cells = 0
    for series_index in range(len(forecast.series_ids)):
        rows_by_lead = []
        for lead in range(len(forecast.timestamps)):
            rows = history.get((series_index, lead), [])
            current = _anchor_values(forecast, series_index, lead)
            grid.validate(current)
            try:
                scores = _initial_scores(grid, rows, origin)
            except DomainError:
                rows_by_lead.append(
                    {
                        level: float(forecast.quantiles[level][series_index][lead])
                        for _, level in source_levels
                    }
                )
                uncalibrated_cells += 1
                continue
            if method == "cqr":
                calibrated = grid.adjust(current, cqr_offsets(scores))
            else:
                engine = None
                for cell, values in sorted(rows, key=lambda item: item[0].origin):
                    if cell.split != "selection" or cell.available_at > origin:
                        continue
                    if engine is None:
                        try:
                            seed = _initial_scores(grid, rows, cell.origin)
                        except DomainError:
                            continue
                        engine = AdaptiveCQR(grid, seed, gamma=gamma)
                    issued = engine.issue(cell.origin, values)
                    engine.enqueue(cell, issued)
                if engine is None:
                    engine = AdaptiveCQR(grid, scores, gamma=gamma)
                calibrated = engine.issue(origin, current)
            mapped = np.interp(
                [level for level, _ in source_levels], ANCHORS, calibrated
            )
            mapped = np.maximum.accumulate(mapped)
            rows_by_lead.append(
                {
                    key: float(value)
                    for (_, key), value in zip(source_levels, mapped, strict=True)
                }
            )
            calibrated_cells += 1
        for _, level in source_levels:
            output[level].append(tuple(float(values[level]) for values in rows_by_lead))
    quantiles = {str(level): tuple(output[level]) for _, level in source_levels}
    return forecast.model_copy(
        update={
            "provider_revision": f"{forecast.provider_revision};calibration={method}-v1",
            "quantiles": quantiles,
            "assumptions": (
                *forecast.assumptions,
                f"pipeline marginal quantile calibration={method}; gamma={gamma:g}; "
                f"calibrated_cells={calibrated_cells}; "
                f"uncalibrated_cells={uncalibrated_cells}",
            ),
        }
    )
