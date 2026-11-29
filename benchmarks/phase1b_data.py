"""Read prepared Phase 1b panels and build only exploration/selection requests."""

from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from forecast_anything.contracts import ForecastRequest, Observation, Snapshot
from forecast_anything.providers.base import frequency_step

from .prepare import digest, load_manifest

SCORABLE_PARTITIONS = ("exploration", "selection")


@dataclass(frozen=True)
class SeriesPanel:
    series_id: str
    unit: str
    timestamps: tuple[datetime, ...]
    available_at: tuple[datetime, ...]
    values: tuple[float | None, ...]

    def history_start(self, origin_index: int, origin: datetime) -> int:
        """Use the latest complete history segment without filling missing values."""
        start = origin_index
        while start >= 0:
            value = self.values[start]
            if value is None or self.available_at[start] > origin:
                break
            start -= 1
        return start + 1


@dataclass(frozen=True)
class ForecastJob:
    dataset: str
    domain: str
    partition: str
    origin: datetime
    series: tuple[SeriesPanel, ...]
    horizon: int
    period: int
    frequency: str
    unit: str

    @property
    def series_ids(self) -> tuple[str, ...]:
        return tuple(panel.series_id for panel in self.series)

    @property
    def targets(self) -> tuple[datetime, ...]:
        step = frequency_step(self.frequency)
        return tuple(self.origin + step * (index + 1) for index in range(self.horizon))


def _read_timestamp(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        raise ValueError("phase1b timestamps must include a timezone")
    return parsed.astimezone(UTC)


def load_panels(
    manifest: Path, prepared: Path
) -> tuple[dict, dict[str, list[SeriesPanel]]]:
    """Validate prepared input hashes and return immutable sorted series panels."""
    specification = load_manifest(manifest)
    preparation = json.loads((prepared / "preparation.json").read_text())
    if preparation.get("manifest_sha256") != digest(manifest):
        raise ValueError("prepared data do not match the phase1b manifest")
    datasets = {}
    for name, metadata in preparation["datasets"].items():
        path = prepared / f"{name}.csv"
        if digest(path) != metadata["prepared_sha256"]:
            raise ValueError(f"prepared data checksum mismatch: {name}")
        rows = defaultdict(list)
        with path.open(newline="") as stream:
            for row in csv.DictReader(stream):
                value = None if row["value"] == "" else float(row["value"])
                if value is not None and not math.isfinite(value):
                    raise ValueError(f"non-finite prepared value in {name}")
                rows[row["series_id"]].append(
                    (
                        _read_timestamp(row["event_time"]),
                        _read_timestamp(row["available_at"]),
                        value,
                        row["unit"],
                    )
                )
        datasets[name] = []
        for series_id, values in sorted(rows.items()):
            values.sort(key=lambda value: value[0])
            times = tuple(row[0] for row in values)
            if len(set(times)) != len(times):
                raise ValueError(f"duplicate prepared timestamp in {name}/{series_id}")
            units = {row[3] for row in values}
            if len(units) != 1:
                raise ValueError(f"inconsistent unit in {name}/{series_id}")
            datasets[name].append(
                SeriesPanel(
                    series_id,
                    next(iter(units)),
                    times,
                    tuple(row[1] for row in values),
                    tuple(row[2] for row in values),
                )
            )
    if set(datasets) - set(specification["datasets"]):
        raise ValueError("prepared data contain an undeclared dataset")
    return specification, datasets


def _calendar_groups(panels: list[SeriesPanel]):
    grouped = defaultdict(list)
    for panel in panels:
        grouped[panel.timestamps].append(panel)
    return tuple(
        tuple(sorted(group, key=lambda panel: panel.series_id))
        for _, group in sorted(grouped.items(), key=lambda item: item[0][0])
    )


def _valid_panel(panel: SeriesPanel, origin: datetime, horizon: int, minimum: int):
    try:
        index = panel.timestamps.index(origin)
    except ValueError:
        return False
    if index + 1 < minimum or index + horizon >= len(panel.timestamps):
        return False
    history_start = panel.history_start(index, origin)
    if index + 1 - history_start < minimum:
        return False
    history_slice = slice(history_start, index + 1)
    target_slice = slice(index + 1, index + horizon + 1)
    return all(
        value is not None and available <= origin
        for value, available in zip(
            panel.values[history_slice], panel.available_at[history_slice], strict=True
        )
    ) and all(value is not None for value in panel.values[target_slice])


def validate_selection_origin_minima(specification, datasets, split):
    """Require manifest minima after complete-case scorable checks."""
    counts = {}
    for name, panels in datasets.items():
        config = specification["datasets"][name]
        minimum = config.get("min_selection_origins", 0)
        frozen_series = split["datasets"][name]["series"]
        for panel in panels:
            origins = frozen_series[panel.series_id]["origins"]["selection"]
            scorable = sum(
                _valid_panel(
                    panel,
                    _read_timestamp(value),
                    config["horizon"],
                    config.get("min_history", 1),
                )
                for value in origins
            )
            counts[(name, panel.series_id)] = scorable
            if scorable < minimum:
                raise ValueError(
                    f"selection split for {name}/{panel.series_id} has "
                    f"{scorable} scorable origins; requires {minimum}"
                )
    return counts


def forecast_jobs(
    specification: dict,
    datasets: dict[str, list[SeriesPanel]],
    split: dict,
    partition: str,
):
    """Yield complete cases from a frozen scorable partition only."""
    if partition not in SCORABLE_PARTITIONS:
        raise ValueError("phase1b runner accepts exploration or selection only")
    return _partition_jobs(specification, datasets, split, partition)


def _partition_jobs(specification, datasets, split, partition):
    """Complete cases of one frozen partition. Only the guarded V1 holdout
    runner (benchmarks/v1_holdout.py) may request "final"."""
    for name, panels in datasets.items():
        config = specification["datasets"][name]
        frozen = split["datasets"][name]["series"]
        for calendar_group in _calendar_groups(panels):
            origins = sorted(
                {
                    _read_timestamp(value)
                    for panel in calendar_group
                    for value in frozen[panel.series_id]["origins"][partition]
                }
            )
            for origin in origins:
                selected = tuple(
                    panel
                    for panel in calendar_group
                    if origin.isoformat()
                    in frozen[panel.series_id]["origins"][partition]
                    and _valid_panel(
                        panel,
                        origin,
                        config["horizon"],
                        config.get("min_history", 1),
                    )
                )
                if not selected:
                    continue
                if len({panel.unit for panel in selected}) != 1:
                    raise ValueError(f"incompatible units in {name}")
                yield ForecastJob(
                    name,
                    config["domain"],
                    partition,
                    origin,
                    selected,
                    config["horizon"],
                    config["period"],
                    config["frequency"],
                    selected[0].unit,
                )


def request_for(
    job: ForecastJob, known_future: Snapshot | None = None
) -> ForecastRequest:
    observations = []
    for panel in job.series:
        index = panel.timestamps.index(job.origin)
        history_start = panel.history_start(index, job.origin)
        history_rows = tuple(
            Observation(
                series_id=panel.series_id,
                event_time=panel.timestamps[offset],
                available_at=panel.available_at[offset],
                revision="phase1b",
                value=panel.values[offset],
                unit=panel.unit,
            )
            for offset in range(history_start, index + 1)
            if panel.available_at[offset] <= job.origin
        )
        observations.extend(history_rows)
    request = ForecastRequest(
        snapshot=Snapshot(
            snapshot_id=f"phase1b-{job.dataset}-{job.partition}",
            as_of=job.origin,
            observations=tuple(observations),
            assumptions=("frozen phase1b calendar; available_at filtered at origin",),
        ),
        horizon=job.horizon,
        frequency=job.frequency,
        known_future=known_future,
        options={"period": job.period},
    )
    return request


def outcomes_for(job: ForecastJob):
    histories, actuals, available = [], [], []
    for panel in job.series:
        index = panel.timestamps.index(job.origin)
        history_start = panel.history_start(index, job.origin)
        histories.append(
            tuple(float(value) for value in panel.values[history_start : index + 1])
        )
        target_start = index + 1
        actuals.append(
            tuple(
                float(value)
                for value in panel.values[target_start : target_start + job.horizon]
            )
        )
        available.append(
            tuple(panel.available_at[target_start : target_start + job.horizon])
        )
    return tuple(histories), tuple(actuals), tuple(available)
