"""Durable per-origin checkpoints for long frozen multi-series replays."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


class ForecastCheckpoint:
    """Append completed forecast jobs and resume only matching frozen runs."""

    def __init__(
        self,
        directory: Path,
        identity: dict,
        expected_keys: set[str],
        *,
        splits: tuple[str, ...] = ("exploration", "selection"),
    ):
        """Only the guarded V1 holdout runner passes splits=("final",)."""
        self.splits = frozenset(splits)
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.data_path = self.directory / "forecast_checkpoint.jsonl"
        self.meta_path = self.directory / "forecast_checkpoint.json"
        self.expected_keys = set(expected_keys)
        self.records = {}
        expected_meta = {"schema_version": 1, "identity": identity}
        if self.meta_path.exists():
            recorded = json.loads(self.meta_path.read_text())
            if recorded != expected_meta:
                raise ValueError("forecast checkpoint does not match this frozen run")
        elif self.data_path.exists() and self.data_path.stat().st_size:
            raise ValueError("forecast checkpoint metadata is missing")
        else:
            temporary = self.meta_path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps(expected_meta, sort_keys=True, allow_nan=False) + "\n"
            )
            temporary.replace(self.meta_path)
        self._load_records()

    def _load_records(self) -> None:
        if not self.data_path.exists():
            return
        with self.data_path.open("r+b") as stream:
            while True:
                line_start = stream.tell()
                raw = stream.readline()
                if not raw:
                    break
                if not raw.endswith(b"\n"):
                    stream.truncate(line_start)
                    break
                record = json.loads(raw)
                key = record.get("job_key")
                artifact = record.get("artifact", {})
                if key not in self.expected_keys or key in self.records:
                    raise ValueError("forecast checkpoint has an unexpected job key")
                if artifact.get("split") not in self.splits:
                    raise ValueError(
                        "forecast checkpoint contains a reserved holdout row"
                    )
                self.records[key] = record

    def append(self, record: dict) -> None:
        key = record.get("job_key")
        if key not in self.expected_keys or key in self.records:
            raise ValueError("forecast checkpoint job key is invalid or duplicated")
        if record.get("artifact", {}).get("split") not in self.splits:
            raise ValueError("forecast checkpoint cannot store a reserved holdout row")
        encoded = json.dumps(record, sort_keys=True, allow_nan=False) + "\n"
        with self.data_path.open("a") as stream:
            stream.write(encoded)
            stream.flush()
        self.records[key] = record


def forecast_job_key(dataset: str, split: str, origin: str, series_ids) -> str:
    """Return a stable key for one complete dataset, split, and origin panel."""
    encoded = json.dumps(
        [dataset, split, origin, list(series_ids)], separators=(",", ":")
    ).encode()
    return hashlib.sha256(encoded).hexdigest()
