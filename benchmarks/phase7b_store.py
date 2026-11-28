"""Phase 7b C1 panel store: eligible Timestral error panels from the historical checkpoint.

A panel of an earlier origin s is eligible for the evaluated origin t only when s < t and
every target of that series has available_at <= t. The most recent PANEL_CAP eligible
panels are kept. Missing cells never appear: a call is recorded only for complete series.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np

from forecast_anything.uncertainty.history_panels import PANEL_CAP

from .phase7b_panels import CHECKPOINT

RELATIVE_TOLERANCE = 1e-6


@dataclass(frozen=True)
class CallRecord:
    dataset: str
    origin: datetime
    series: tuple[str, ...]
    horizon: int
    median: np.ndarray  # (series, horizon)
    actual: np.ndarray  # (series, horizon)
    available: tuple[datetime, ...]  # latest target availability, per series


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value)


class TimestralPanelStore:
    """Read-only view of a completed or partial phase 7b checkpoint."""

    def __init__(self, directory: Path) -> None:
        lines = (Path(directory) / CHECKPOINT).read_text().splitlines()
        header = json.loads(lines[0])
        if header.get("type") != "header":
            raise ValueError("checkpoint has no identity header")
        self.identity = header["identity"]
        self._by_dataset: dict[str, list[CallRecord]] = {}
        for line in lines[1:]:
            raw = json.loads(line)
            record = CallRecord(
                dataset=raw["dataset"],
                origin=_parse(raw["origin"]),
                series=tuple(raw["series_ids"]),
                horizon=len(raw["targets"]),
                median=np.asarray(raw["median"], dtype=np.float64),
                actual=np.asarray(raw["actual"], dtype=np.float64),
                available=tuple(_parse(stamp) for stamp in raw["target_available"]),
            )
            self._by_dataset.setdefault(record.dataset, []).append(record)
        for records in self._by_dataset.values():
            records.sort(key=lambda item: item.origin)

    def panels(self, dataset: str, series_ids, horizon: int, cutoff: datetime):
        """Return (panels, origins, eligible_count) for the given series at origin `cutoff`."""
        wanted = tuple(series_ids)
        rows, origins = [], []
        eligible = 0
        for record in self._by_dataset.get(dataset, []):
            if record.origin >= cutoff:
                break
            if record.horizon != horizon or not set(wanted) <= set(record.series):
                continue
            positions = [record.series.index(sid) for sid in wanted]
            if max(record.available[position] for position in positions) > cutoff:
                continue
            eligible += 1
            errors = record.actual[positions] - record.median[positions]
            rows.append(errors.reshape(-1))
            origins.append(record.origin)
        if not rows:
            return np.empty((0, horizon * len(wanted))), [], eligible
        chosen = slice(max(0, len(rows) - PANEL_CAP), None)
        return np.vstack(rows)[chosen], origins[chosen], eligible

    def coincidence(self, artifacts: Path) -> dict:
        """Compare the stored medians with the phase 5 artifacts on common origins."""
        index = {
            (record.dataset, record.origin): record
            for records in self._by_dataset.values()
            for record in records
        }
        report: dict[str, dict] = {}
        with Path(artifacts).open() as stream:
            for line in stream:
                row = json.loads(line)
                if row["dataset"] not in self._by_dataset:
                    continue
                key = (row["dataset"], _parse(row["origin"]))
                record = index.get(key)
                if record is None:
                    report.setdefault(row["dataset"], {}).setdefault(
                        "artifact_origins_absent", 0
                    )
                    report[row["dataset"]]["artifact_origins_absent"] += 1
                    continue
                entry = report.setdefault(
                    row["dataset"],
                    {
                        "common_origins": 0,
                        "common_values": 0,
                        "max_abs_diff": 0.0,
                        "max_rel_diff": 0.0,
                        "mismatched_values": 0,
                    },
                )
                entry["common_origins"] += 1
                artifact = np.asarray(
                    row["forecasts"]["timestral_123m"]["quantiles"]["0.5"],
                    dtype=np.float64,
                )
                for artifact_position, sid in enumerate(row["series_ids"]):
                    if sid not in record.series:
                        continue
                    stored = record.median[record.series.index(sid)]
                    diff = np.abs(artifact[artifact_position] - stored)
                    scale = np.maximum(np.abs(artifact[artifact_position]), 1.0)
                    entry["common_values"] += int(diff.size)
                    entry["max_abs_diff"] = max(
                        entry["max_abs_diff"], float(diff.max())
                    )
                    entry["max_rel_diff"] = max(
                        entry["max_rel_diff"], float((diff / scale).max())
                    )
                    entry["mismatched_values"] += int(
                        np.count_nonzero(diff / scale > RELATIVE_TOLERANCE)
                    )
        return report
