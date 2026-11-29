"""Prepare multi-series validation inputs from pinned local training sources."""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path

import numpy as np

from forecast_anything.contracts import DomainError
from forecast_anything.providers.base import frequency_step

from .phase1b_gift import gift_rows
from .phase1b_io import FIELDS
from .phase1b_io import row as _row
from .prepare import digest, load_manifest, timestamp, write_json


def select_m4_daily_ids(
    rows: Iterable[Mapping[str, str]], count: int
) -> tuple[str, ...]:
    """Choose IDs before loading values, using lexical ID order only."""
    if type(count) is not int or count < 1:
        raise ValueError("M4 selection count must be positive")
    daily = sorted(
        row["M4id"]
        for row in rows
        if row.get("Frequency") == "1" and row.get("SP") == "Daily"
    )
    if len(daily) < count:
        raise ValueError(f"M4 Daily training metadata contains only {len(daily)} IDs")
    return tuple(daily[:count])


def _m5_group_keys(row: Mapping[str, str]) -> tuple[str, ...]:
    state, store = row["state_id"], row["store_id"]
    category, department = row["cat_id"], row["dept_id"]
    return (
        "m5:total",
        f"m5:state:{state}",
        f"m5:store:{store}",
        f"m5:category:{category}",
        f"m5:department:{department}",
        f"m5:state_category:{state}:{category}",
    )


def aggregate_m5_groups(
    rows: Iterable[Mapping[str, str]], *, day_count: int | None = None
) -> dict[str, list[int]]:
    """Sum daily counts across total and every requested M5 hierarchy level."""
    totals: dict[str, np.ndarray] = {}
    seen = set()
    for row in rows:
        row_key = (row["item_id"], row["store_id"])
        if row_key in seen:
            raise ValueError("M5 training contains a duplicate item-store series")
        seen.add(row_key)
        keys = _m5_group_keys(row)
        available_days = len(row) - 5
        days = available_days if day_count is None else min(day_count, available_days)
        day_values = np.fromiter(
            (int(row[f"d_{index}"]) for index in range(1, days + 1)),
            dtype=np.int64,
        )
        if (day_values < 0).any():
            raise ValueError("M5 training values cannot be negative")
        for key in keys:
            if key not in totals:
                totals[key] = np.zeros(len(day_values), dtype=np.int64)
            if len(totals[key]) != len(day_values):
                raise ValueError("M5 series have inconsistent daily calendars")
            totals[key] += day_values
    return {key: values.tolist() for key, values in sorted(totals.items())}


def _write_rows(path: Path, rows: Iterable[dict]) -> None:
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def _calendar(path: Path) -> tuple[datetime, ...]:
    dates = {}
    with path.open(newline="") as stream:
        for index, row in enumerate(csv.DictReader(stream), start=1):
            day_id = row.get("d", f"d_{index}")
            dates[day_id] = timestamp(row["date"] + "T00:00:00Z")
    return tuple(dates.values())


def _prepare_m5(
    source: Path,
    config: dict,
    *,
    cutoff: datetime | None = None,
    calendar_only: bool = False,
) -> tuple[list[dict], dict]:
    m5_source = source / config["source"].get("directory", "")
    calendar_path = m5_source / "calendar.csv"
    sales_path = m5_source / "sales_train_validation.csv"
    prices_path = m5_source / "sell_prices.csv"
    if digest(calendar_path) != config["source"]["calendar_sha256"]:
        raise ValueError("M5 calendar checksum mismatch")
    if digest(sales_path) != config["source"]["sales_train_validation_sha256"]:
        raise ValueError("M5 train-validation sales checksum mismatch")
    if digest(prices_path) != config["source"]["sell_prices_sha256"]:
        raise ValueError("M5 sell-prices checksum mismatch")
    calendar = _calendar(calendar_path)
    with sales_path.open(newline="") as stream:
        day_count_total = len(next(csv.reader(stream))) - 5
    if day_count_total < 1 or day_count_total > len(calendar):
        raise ValueError("M5 train-validation columns do not align with calendar")
    calendar = calendar[:day_count_total]
    if calendar_only:
        day_count = 0
    elif cutoff is None:
        raise ValueError("M5 values require a frozen scorable cutoff")
    else:
        day_count = sum(date + timedelta(days=1) <= cutoff for date in calendar)
    with sales_path.open(newline="") as stream:
        groups = aggregate_m5_groups(csv.DictReader(stream), day_count=day_count)
    rows = [
        _row(
            series_id,
            date + timedelta(days=1),
            values[index] if index < len(values) else None,
            config["unit"],
        )
        for series_id, values in groups.items()
        for index, date in enumerate(calendar)
    ]
    return rows, {
        "series_ids": sorted(groups),
        "series_count": len(groups),
        "source_files_used": ["calendar.csv", "sales_train_validation.csv"],
        "source_files_verified": [
            "calendar.csv",
            "sales_train_validation.csv",
            "sell_prices.csv",
        ],
    }


def _m4_cells(row: dict) -> list[str]:
    cells = []
    for name, value in row.items():
        if name == "V1":
            continue
        cells.extend(value if name is None and value else [value])
    values = [(value or "").strip() for value in cells]
    while values and not values[-1]:
        values.pop()
    return values


def _m4_values(row: dict, count: int | None = None) -> list[float]:
    values = _m4_cells(row)
    selected = values if count is None else values[:count]
    if not selected or any(not value for value in selected):
        raise ValueError(f"M4 training series {row.get('V1')} has missing values")
    parsed = [float(value) for value in selected]
    if any(not math.isfinite(value) for value in parsed):
        raise ValueError(f"M4 training series {row.get('V1')} is non-finite")
    return parsed


def _prepare_m4(
    source: Path,
    config: dict,
    *,
    cutoffs: dict[str, datetime] | None = None,
    calendar_only: bool = False,
) -> tuple[list[dict], dict]:
    files = config["source"]
    info, train = source / files["info_path"], source / files["train_path"]
    if digest(info) != files["info_sha256"] or digest(train) != files["train_sha256"]:
        raise ValueError("M4 Daily training source checksum mismatch")
    with info.open(newline="") as stream:
        metadata = list(csv.DictReader(stream))
    selected = select_m4_daily_ids(metadata, config["selected_series_count"])
    info_by_id = {row["M4id"]: row for row in metadata if row["M4id"] in selected}
    values_by_id = {}
    with train.open(newline="") as stream:
        for row in csv.DictReader(stream):
            series_id = row.get("V1")
            if series_id in info_by_id:
                if series_id in values_by_id:
                    raise ValueError(f"duplicate M4 Daily training ID: {series_id}")
                cells = _m4_cells(row)
                start = datetime.strptime(
                    info_by_id[series_id]["StartingDate"], "%d-%m-%y %H:%M"
                ).replace(tzinfo=UTC)
                cutoff = (
                    None if cutoffs is None else cutoffs.get(f"m4_daily:{series_id}")
                )
                count = (
                    0
                    if calendar_only or cutoff is None
                    else min(len(cells), max(0, (cutoff - start).days + 1))
                )
                prefix = _m4_values(row, count) if count else []
                values_by_id[series_id] = (len(cells), prefix)
    if set(values_by_id) != set(selected):
        raise ValueError(
            "M4 Daily selected training IDs are absent from Daily-train.csv"
        )
    rows = []
    for series_id in selected:
        start = datetime.strptime(
            info_by_id[series_id]["StartingDate"], "%d-%m-%y %H:%M"
        ).replace(tzinfo=UTC)
        total_count, prefix = values_by_id[series_id]
        rows.extend(
            _row(
                f"m4_daily:{series_id}",
                start + timedelta(days=index),
                prefix[index] if index < len(prefix) else None,
                config["unit"],
            )
            for index in range(total_count)
        )
    return rows, {
        "series_ids": [f"m4_daily:{series_id}" for series_id in selected],
        "series_count": len(selected),
        "m4_ids": list(selected),
        "source_files_used": [files["info_path"], files["train_path"]],
        "test_file_read": False,
    }


def _prepare_existing(
    source: Path,
    config: dict,
    *,
    cutoff: datetime | None = None,
    calendar_only: bool = False,
) -> tuple[list[dict], dict]:
    path = source / config["source_file"]
    rows = []
    with path.open(newline="") as stream:
        for row in csv.DictReader(stream):
            if row.get("series_id") == config["series_id"]:
                event_time = timestamp(row["event_time"])
                rows.append(
                    {
                        **{key: row[key] for key in FIELDS if key != "value"},
                        "value": row["value"]
                        if not calendar_only
                        and cutoff is not None
                        and event_time <= cutoff
                        else "",
                    }
                )
    if not rows:
        raise ValueError(f"prepared source series is missing: {config['series_id']}")
    return rows, {"series_ids": [config["series_id"]], "series_count": 1}


def _cutoff(split, dataset, series_id, config, partitions=("exploration", "selection")):
    if split is None:
        return None
    series = split["datasets"][dataset]["series"][series_id]
    origins = [
        timestamp(value)
        for partition in partitions
        for value in series["origins"][partition]
    ]
    if not origins:
        return None
    latest = max(origins)
    return latest + frequency_step(config["frequency"]) * config["horizon"]


def _cutoffs(split, dataset, config, partitions=("exploration", "selection")):
    if split is None or dataset not in split["datasets"]:
        return {}
    return {
        series_id: _cutoff(split, dataset, series_id, config, partitions)
        for series_id in split["datasets"][dataset]["series"]
    }


def _gift_path(source_directory: Path, source_file: str) -> Path:
    """Use the same ignored cache directory as compare_timestral.py."""
    return Path(source_directory).parent / "gift-eval" / source_file


def prepare_phase1b(
    manifest: Path,
    source_directory: Path,
    destination: Path,
    *,
    split_file: Path | None = None,
    calendar_only: bool = False,
    final_datasets: frozenset[str] = frozenset(),
) -> dict:
    """Freeze calendars first, then materialize scorable values through selection.

    Only the guarded V1 holdout runner passes final_datasets, to materialize
    those datasets' values through their final targets in its own directory.
    """
    manifest = Path(manifest)
    source_directory, destination = Path(source_directory), Path(destination)
    specification = load_manifest(manifest)
    split = None
    if not calendar_only:
        if split_file is None:
            raise ValueError("value preparation requires a frozen split file")
        split = json.loads(Path(split_file).read_text())
        if split.get("manifest_sha256") != digest(manifest):
            raise ValueError("frozen split does not match the phase1b manifest")
    destination.mkdir(parents=True, exist_ok=True)
    metadata = {
        "manifest_sha256": digest(manifest),
        "calendar_only": calendar_only,
        "datasets": {},
        "unavailable_optional": [],
    }
    for name, config in specification["datasets"].items():
        partitions = ("exploration", "selection") + (
            ("final",) if name in final_datasets else ()
        )
        dataset_cutoffs = (
            _cutoffs(split, name, config, partitions) if split is not None else {}
        )
        if config["recipe"] == "gift_development":
            path = _gift_path(source_directory, config["source_file"])
            if not path.is_file():
                if config.get("optional", False):
                    metadata["unavailable_optional"].append(name)
                    continue
                raise FileNotFoundError(f"required GIFT-Eval input is missing: {path}")
            try:
                frequency_step(config["frequency"])
            except DomainError:
                if config.get("optional", False):
                    metadata["unavailable_optional"].append(
                        f"{name}:unsupported_frequency:{config.get('frequency', 'missing')}"
                    )
                    continue
                raise
            rows, detail = gift_rows(
                path,
                name,
                config,
                cutoffs=dataset_cutoffs,
                calendar_only=calendar_only,
            )
            detail["source_sha256"] = digest(path)
            detail["source_revision"] = config.get("source_revision")
        elif config["recipe"] == "m5_hierarchy":
            cutoffs = [value for value in dataset_cutoffs.values() if value is not None]
            cutoff = max(cutoffs) if cutoffs else None
            rows, detail = _prepare_m5(
                source_directory,
                config,
                cutoff=cutoff,
                calendar_only=calendar_only,
            )
        elif config["recipe"] == "m4_daily_training":
            rows, detail = _prepare_m4(
                source_directory,
                config,
                cutoffs=dataset_cutoffs,
                calendar_only=calendar_only,
            )
        else:
            series_cutoff = dataset_cutoffs.get(config["series_id"])
            rows, detail = _prepare_existing(
                source_directory,
                config,
                cutoff=series_cutoff,
                calendar_only=calendar_only,
            )
        output = destination / f"{name}.csv"
        _write_rows(output, rows)
        metadata["datasets"][name] = {
            **detail,
            "rows": len(rows),
            "prepared_sha256": digest(output),
        }
    write_json(destination / "preparation.json", metadata)
    return metadata


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest", type=Path, default=Path("benchmarks/phase1b-manifest.yaml")
    )
    parser.add_argument("--source-directory", type=Path, default=Path(".local/data"))
    parser.add_argument("--output", type=Path, default=Path(".local/phase1b/data"))
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--calendar-only", action="store_true")
    mode.add_argument("--split-file", type=Path)
    args = parser.parse_args()
    result = prepare_phase1b(
        args.manifest,
        args.source_directory,
        args.output,
        split_file=args.split_file,
        calendar_only=args.calendar_only,
    )
    print(
        json.dumps(
            {
                "datasets": result["datasets"],
                "unavailable_optional": result["unavailable_optional"],
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
