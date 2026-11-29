"""Phase 7 evaluation units from phase5 artifacts and the prepared histories.

A unit is one primary quantity: retail groups the 10 stores over 28 days (one unit per
origin); energy, macro and web_traffic use one series over the horizon.

- Timestral quantiles and actuals come from the phase5 artifacts (exploration and
  selection only; holdout rows are rejected, never read).
- C1 panels are Timestral errors of earlier artifact origins matured by the unit's
  origin (every actual available at or before the origin).
- C2 and C3 panels are seasonal naive errors from the full prepared history, usable
  only when every value they use is observed and was available by the unit's origin,
  capped at PANEL_CAP most recent panels (uncertainty/history_panels.py).
"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from forecast_anything.uncertainty.history_panels import (
    PANEL_CAP,
    SeriesGrid,
    build_grids,
    usable_panels,
)
from forecast_anything.uncertainty.seasonal_panels import timestral_median_errors

PRIMARY_DOMAINS = ("retail", "energy", "macro", "web_traffic")
MEMBER = "timestral_123m"
STORE_PREFIX = "m5:store:"
LEVEL_KEYS = (
    "0.01",
    "0.05",
    "0.1",
    "0.15",
    "0.2",
    "0.25",
    "0.3",
    "0.35",
    "0.4",
    "0.45",
    "0.5",
    "0.55",
    "0.6",
    "0.65",
    "0.7",
    "0.75",
    "0.8",
    "0.85",
    "0.9",
    "0.95",
    "0.99",
)
LEVELS = np.array([float(key) for key in LEVEL_KEYS])
HISTORY_STEP_SECONDS = {
    "m5_hierarchy": 86400,
    "m4_daily": 86400,
    "energy_active": 3600,
    "energy_reactive": 3600,
    "wikipedia": 86400,
}


@dataclass(frozen=True)
class Unit:
    domain: str
    group: str
    dataset: str
    series: tuple[str, ...]
    origin: datetime
    split: str
    horizon: int
    stride: int
    period: int
    grid: np.ndarray  # (series * horizon, levels), cell = series * horizon + lead
    median: np.ndarray  # (series * horizon,)
    actual: np.ndarray  # (series, horizon)
    scale: float
    matured_at: datetime
    timestral_error: np.ndarray  # (series * horizon,)

    @property
    def key(self) -> str:
        return f"{self.group}|{self.origin.isoformat()}"


def _parse(stamp: str) -> datetime:
    value = datetime.fromisoformat(stamp)
    if value.tzinfo is None:
        raise ValueError("timezone-aware timestamps required")
    return value


def _quantile_grid(payload, index, horizon: int) -> np.ndarray:
    """Return (series, horizon, levels) from a Timestral quantile payload."""
    quantiles = payload["quantiles"]
    if sorted(quantiles) != sorted(LEVEL_KEYS):
        raise ValueError("timestral quantile levels differ from the declared 21 levels")
    stack = np.empty((len(index), horizon, len(LEVEL_KEYS)), dtype=np.float64)
    for position, key in enumerate(LEVEL_KEYS):
        stack[:, :, position] = np.asarray(quantiles[key], dtype=np.float64)[index]
    return stack


def _row_units(row, domain: str) -> list[Unit]:
    """Build the units of one artifact row; retail groups its store series."""
    origin = _parse(row["origin"])
    horizon = int(row["horizon"])
    period = int(row["period"])
    stride = int(row["stride"])
    member = row["forecasts"][MEMBER]
    ids = list(row["series_ids"])
    actual_all = np.asarray(row["actual"], dtype=np.float64)
    available_all = [
        [_parse(stamp) for stamp in line] for line in row["actual_available_at"]
    ]
    if domain == "retail":
        chosen = tuple(sid for sid in ids if sid.startswith(STORE_PREFIX))
        if len(chosen) != 10:
            raise ValueError("retail rows must contain the 10 store series")
        groups = [(row["dataset"], chosen)]
    else:
        groups = [(f"{row['dataset']}|{sid}", (sid,)) for sid in ids]
    units = []
    for group, series in groups:
        index = [ids.index(sid) for sid in series]
        grid = _quantile_grid(member, index, horizon).reshape(
            len(series) * horizon, len(LEVEL_KEYS)
        )
        median = grid[:, LEVEL_KEYS.index("0.5")]
        actual = actual_all[index]
        matured = max(stamp for i in index for stamp in available_all[i])
        scale = sum(
            float(row["series_context"][sid]["history_scale"]) for sid in series
        )
        units.append(
            Unit(
                domain=domain,
                group=group,
                dataset=row["dataset"],
                series=series,
                origin=origin,
                split=row["split"],
                horizon=horizon,
                stride=stride,
                period=period,
                grid=grid,
                median=median,
                actual=actual,
                scale=scale,
                matured_at=matured,
                timestral_error=timestral_median_errors(actual.reshape(-1), median),
            )
        )
    return units


def load_histories(data_dir) -> dict[str, dict[str, SeriesGrid]]:
    """Read the prepared CSV histories of the datasets used by the primary domains."""
    histories = {}
    for dataset, step in HISTORY_STEP_SECONDS.items():
        observed: dict[str, list[tuple[int, float | None, int]]] = {}
        with (Path(data_dir) / f"{dataset}.csv").open() as stream:
            for record in csv.DictReader(stream):
                event = int(datetime.fromisoformat(record["event_time"]).timestamp())
                available = int(
                    datetime.fromisoformat(record["available_at"]).timestamp()
                )
                value = None if record["value"] == "" else float(record["value"])
                observed.setdefault(record["series_id"], []).append(
                    (event, value, available)
                )
        histories[dataset] = build_grids(observed, step)
    return histories


def load_units(path, data_dir) -> tuple[dict[str, list[Unit]], dict]:
    """Read artifact rows once; return units per primary domain and the histories."""
    histories = load_histories(data_dir)
    units: dict[str, list[Unit]] = {domain: [] for domain in PRIMARY_DOMAINS}
    with open(path) as stream:
        for line in stream:
            row = json.loads(line)
            if row["split"] not in {"exploration", "selection"}:
                raise ValueError(
                    "unexpected split in artifacts; holdout must not be read"
                )
            domain = row["domain"]
            if domain in PRIMARY_DOMAINS:
                units[domain].extend(_row_units(row, domain))
    for domain in units:
        units[domain].sort(key=lambda unit: (unit.group, unit.origin))
    return units, histories


def timestral_prior_panels(unit: Unit, group_units: list[Unit]) -> np.ndarray | None:
    """C1 panels: Timestral errors of earlier artifact origins matured by the unit origin."""
    rows = [
        other.timestral_error
        for other in group_units
        if other.origin < unit.origin and other.matured_at <= unit.origin
    ]
    return np.vstack(rows) if rows else None


def history_panels(unit: Unit, histories) -> tuple[np.ndarray, int]:
    """C2 and C3 panels from the full history: the most recent PANEL_CAP usable ones."""
    grids = [histories[unit.dataset][sid] for sid in unit.series]
    return usable_panels(
        grids,
        horizon=unit.horizon,
        period=unit.period,
        as_of=int(unit.origin.timestamp()),
        cap=PANEL_CAP,
    )


def group_index(units: list[Unit]) -> dict[str, list[Unit]]:
    grouped: dict[str, list[Unit]] = {}
    for unit in units:
        grouped.setdefault(unit.group, []).append(unit)
    return grouped


def event_maxima(unit: Unit) -> float:
    """Window maximum of the actual event series (daily totals for retail)."""
    return float(np.max(unit.actual.sum(axis=0)))
