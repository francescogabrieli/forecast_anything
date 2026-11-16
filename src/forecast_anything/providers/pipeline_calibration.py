"""CQR and delayed ACI over causally corrected pipeline backtests."""

from datetime import UTC, datetime

import numpy as np

from ..contracts import DomainError, ForecastResult
from ..evaluation.conformal import (
    ANCHORS,
    AdaptiveCQR,
    CalibrationCell,
    QuantileGrid,
    cqr_offsets,
    fit_scores,
)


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
    cells = [cell for cell, _ in rows if cell.split == "exploration"]
    try:
        scores = fit_scores(grid, cells, cutoff)
        cqr_offsets(scores)
    except ValueError as error:
        raise DomainError(
            "pipeline_calibration_history_insufficient",
            {"required_mature_cells": 10},
        ) from error
    return scores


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
    output = {level: [] for level in ANCHORS}
    for series_index in range(len(forecast.series_ids)):
        rows_by_lead = []
        for lead in range(len(forecast.timestamps)):
            rows = history.get((series_index, lead), [])
            scores = _initial_scores(grid, rows, origin)
            current = _anchor_values(forecast, series_index, lead)
            grid.validate(current)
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
            rows_by_lead.append(calibrated)
        for level_index, level in enumerate(ANCHORS):
            output[level].append(
                tuple(float(values[level_index]) for values in rows_by_lead)
            )
    quantiles = {str(level): tuple(output[level]) for level in ANCHORS}
    return forecast.model_copy(
        update={
            "provider_revision": f"{forecast.provider_revision};calibration={method}-v1",
            "quantiles": quantiles,
            "assumptions": (
                *forecast.assumptions,
                f"pipeline marginal quantile calibration={method}; gamma={gamma:g}",
            ),
        }
    )
