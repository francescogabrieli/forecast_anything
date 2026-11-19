"""Freeze per-series calendars and development/validation origin assignments."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from datetime import datetime
from pathlib import Path

from .prepare import digest, load_manifest, timestamp, write_json

PARTITIONS = ("exploration", "selection", "final")


def _hash_json(value) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _series_calendars(path: Path) -> dict[str, tuple[datetime, ...]]:
    values: dict[str, list[datetime]] = {}
    with Path(path).open(newline="") as stream:
        for row in csv.DictReader(stream):
            series_id = row.get("series_id")
            if not series_id or not row.get("event_time"):
                raise ValueError("prepared calendar lacks series_id or event_time")
            values.setdefault(series_id, []).append(timestamp(row["event_time"]))
    calendars = {series_id: tuple(sorted(rows)) for series_id, rows in values.items()}
    if any(
        not calendar or len(calendar) != len(set(calendar))
        for calendar in calendars.values()
    ):
        raise ValueError("prepared series calendars must contain unique timestamps")
    return calendars


def _targets(
    calendar: tuple[datetime, ...], origins: tuple[datetime, ...], horizon: int
):
    indices = {value: index for index, value in enumerate(calendar)}
    return tuple(
        calendar[index]
        for origin in origins
        for index in range(indices[origin] + 1, indices[origin] + horizon + 1)
    )


def _candidate_origins(calendar, config, partition=None):
    horizon = config["horizon"]
    stride = config.get(f"{partition}_stride", config["origin_stride"])
    if type(stride) is not int or stride < 1:
        raise ValueError(f"{partition or 'origin'} stride must be a positive integer")
    minimum = config.get("min_history", 1)
    return tuple(
        calendar[index] for index in range(minimum - 1, len(calendar) - horizon, stride)
    )


def _explicit_origins(calendar, config, historical_targets):
    bounds = config["split_bounds"]
    policy = config.get("final_origin_policy", "fresh_window")
    origins = {
        "exploration": tuple(
            origin
            for origin in _candidate_origins(calendar, config, "exploration")
            if timestamp(bounds["exploration_start"])
            <= origin
            <= timestamp(bounds["exploration_end"])
        ),
        "selection": tuple(
            origin
            for origin in _candidate_origins(calendar, config, "selection")
            if timestamp(bounds["selection_start"])
            <= origin
            <= timestamp(bounds["selection_end"])
        ),
        "final": (),
    }
    if policy != "previously_evaluated":
        origins["final"] = tuple(
            origin
            for origin in _candidate_origins(calendar, config, "final")
            if timestamp(bounds["final_start"])
            <= origin
            <= timestamp(bounds["final_end"])
        )
    return origins


def _tail_count_origins(calendar, config, historical_targets):
    final_candidates = _candidate_origins(calendar, config, "final")
    fresh = []
    historical = set(historical_targets)
    for origin in final_candidates:
        targets = _targets(calendar, (origin,), config["horizon"])
        if not historical.intersection(targets):
            fresh.append(origin)
    counts = config["tail_origin_counts"]
    final = tuple(fresh[-counts["final"] :]) if counts["final"] else ()
    final_start = final[0] if final else None
    before = tuple(
        origin
        for origin in _candidate_origins(calendar, config, "exploration")
        if final_start is None or origin < final_start
    )
    exploration_count = min(counts["exploration"], len(before))
    exploration = before[:exploration_count]
    exploration_end = exploration[-1] if exploration else None
    remaining = tuple(
        origin
        for origin in _candidate_origins(calendar, config, "selection")
        if (exploration_end is None or origin > exploration_end)
        and (final_start is None or origin < final_start)
    )
    if final:
        first_final_target = min(_targets(calendar, final, config["horizon"]))
        remaining = tuple(
            origin
            for origin in remaining
            if max(_targets(calendar, (origin,), config["horizon"]))
            < first_final_target
        )
    selection = remaining[-counts["selection"] :] if counts["selection"] else ()
    return {
        "exploration": tuple(exploration),
        "selection": tuple(selection),
        "final": tuple(final),
    }


def _history_id(series_id: str) -> str:
    if series_id.startswith("m4_daily:"):
        return series_id.partition(":")[2]
    if series_id == "m5:total":
        return "m5:all_stores_all_items"
    return series_id


def _series_record(series_id, calendar, config, historical_targets):
    if "split_bounds" in config:
        assigned = _explicit_origins(calendar, config, historical_targets)
    else:
        assigned = _tail_count_origins(calendar, config, historical_targets)
    final_targets = _targets(calendar, assigned["final"], config["horizon"])
    selection_targets = _targets(calendar, assigned["selection"], config["horizon"])
    if set(selection_targets).intersection(final_targets):
        raise ValueError(
            f"selection split for {series_id} overlaps reserved final targets"
        )
    reused = set(final_targets).intersection(historical_targets)
    if reused:
        first = min(reused).isoformat()
        raise ValueError(
            f"final split for {series_id} reuses a historical target timestamp: {first}"
        )
    minimum_selection = config.get("min_selection_origins", 0)
    if len(assigned["selection"]) < minimum_selection:
        raise ValueError(
            f"selection split for {series_id} has {len(assigned['selection'])} "
            f"origins; requires {minimum_selection}"
        )
    serialized = {
        partition: [origin.isoformat() for origin in assigned[partition]]
        for partition in PARTITIONS
    }
    boundaries = {
        "exploration_end": max(assigned["exploration"]).isoformat()
        if assigned["exploration"]
        else None,
        "selection_start": min(assigned["selection"]).isoformat()
        if assigned["selection"]
        else None,
        "selection_end": max(assigned["selection"]).isoformat()
        if assigned["selection"]
        else None,
        "final_start": min(assigned["final"]).isoformat()
        if assigned["final"]
        else None,
        "final_end": max(assigned["final"]).isoformat() if assigned["final"] else None,
    }
    return {
        "calendar_count": len(calendar),
        "calendar_sha256": _hash_json([value.isoformat() for value in calendar]),
        "horizon": config["horizon"],
        "period": config["period"],
        "stride": config["origin_stride"],
        "strides": {
            partition: config.get(f"{partition}_stride", config["origin_stride"])
            for partition in PARTITIONS
        },
        "min_history": config.get("min_history", 1),
        "boundaries": boundaries,
        "origin_count": {key: len(value) for key, value in serialized.items()},
        "origin_sha256": {key: _hash_json(value) for key, value in serialized.items()},
        "origins": serialized,
        "historical_target_count": len(historical_targets),
        "historical_target_sha256": _hash_json(
            [value.isoformat() for value in sorted(historical_targets)]
        ),
        "final_target_count": len(final_targets),
        "final_target_sha256": _hash_json(
            sorted(value.isoformat() for value in final_targets)
        ),
    }


def freeze_phase1b(manifest: Path, prepared: Path) -> dict:
    """Freeze metadata after preparation and before any provider evaluation."""
    manifest, prepared = Path(manifest), Path(prepared)
    specification = load_manifest(manifest)
    history_path = manifest.parent / specification["historical_targets_file"]
    history = json.loads(history_path.read_text())
    if history.get("schema_version") != 1:
        raise ValueError("unsupported historical target archive schema")
    histories = history.get("series", {})
    preparation_path = prepared / "preparation.json"
    preparation = json.loads(preparation_path.read_text())
    if preparation.get("manifest_sha256") != digest(manifest):
        raise ValueError("prepared data do not match the phase1b manifest")
    data = {}
    for name, config in specification["datasets"].items():
        if name not in preparation["datasets"]:
            continue
        path = prepared / f"{name}.csv"
        if digest(path) != preparation["datasets"][name]["prepared_sha256"]:
            raise ValueError(f"prepared file checksum mismatch: {name}")
        calendars = _series_calendars(path)
        series_records = {}
        for series_id, calendar in sorted(calendars.items()):
            raw_history = histories.get(_history_id(series_id), {})
            historical_targets = tuple(
                timestamp(value) for value in raw_history.get("target_timestamps", ())
            )
            series_records[series_id] = _series_record(
                series_id, calendar, config, historical_targets
            )
        data[name] = {
            "domain": config["domain"],
            "series_count": len(series_records),
            "series": series_records,
        }
    frozen = {
        "schema_version": 1,
        "manifest_sha256": digest(manifest),
        "historical_targets_file": specification["historical_targets_file"],
        "historical_targets_sha256": digest(history_path),
        "datasets": data,
        "unavailable_optional": preparation.get("unavailable_optional", []),
    }
    frozen["split_sha256"] = _hash_json(frozen)
    return frozen


def validate_frozen_phase1b(split_file: Path, manifest: Path, prepared: Path) -> dict:
    recorded = json.loads(Path(split_file).read_text())
    current = freeze_phase1b(manifest, prepared)
    if recorded != current:
        raise ValueError("frozen split mismatch; freeze a new split before evaluation")
    return recorded


def write_frozen_phase1b(path: Path, frozen: dict) -> None:
    write_json(path, frozen)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest", type=Path, default=Path("benchmarks/phase1b-manifest.yaml")
    )
    parser.add_argument("--prepared", type=Path, default=Path(".local/phase1b/data"))
    parser.add_argument(
        "--output", type=Path, default=Path("benchmarks/splits/phase1b.json")
    )
    args = parser.parse_args()
    frozen = freeze_phase1b(args.manifest, args.prepared)
    write_frozen_phase1b(args.output, frozen)
    print(
        json.dumps(
            {
                "split_sha256": frozen["split_sha256"],
                "datasets": {
                    name: value["series_count"]
                    for name, value in frozen["datasets"].items()
                },
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
