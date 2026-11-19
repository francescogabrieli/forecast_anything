"""Phase 4 checkpoint: reuse verified Timestral and seasonal forecasts, recompute classical members.

Only the forecasts of ETS, Theta and AutoARIMA are recomputed, on the current
classical.py. Timestral 28M/123M and seasonal-naive are copied from the frozen
run-01 checkpoint, whose code is unchanged. The new identity records both the
current classical.py hash and the source checkpoint of the reused forecasts.
"""

from __future__ import annotations

import argparse
import copy
import json
import platform
import sys
from pathlib import Path
from time import perf_counter

from .phase1b_checkpoint import ForecastCheckpoint, forecast_job_key
from .phase1b_data import (
    forecast_jobs,
    load_panels,
    request_for,
    validate_selection_origin_minima,
)
from .phase1b_runner import _checkpoint_identity, _member_request, _providers
from .phase1b_splits import validate_frozen_phase1b
from .prepare import digest, write_json

PARTITIONS = ("exploration", "selection")
REUSED_PROVIDERS = ("seasonal_naive", "timestral_28m", "timestral_123m")
RECOMPUTED_PROVIDERS = ("ets", "theta", "autoarima")
CLASSICAL_SOURCE = "src/forecast_anything/providers/classical.py"
MISSING = "<missing>"


def _differences(recorded, current, path=""):
    """Return the dotted paths where two identity structures disagree."""
    if isinstance(recorded, dict) and isinstance(current, dict):
        found = []
        for key in sorted(set(recorded) | set(current)):
            found.extend(
                _differences(
                    recorded.get(key, MISSING),
                    current.get(key, MISSING),
                    f"{path}.{key}",
                )
            )
        return found
    return [] if recorded == current else [path]


def frozen_jobs(manifest, prepared, split_file):
    """Frozen exploration and selection jobs with their checkpoint keys; never final."""
    frozen = validate_frozen_phase1b(split_file, manifest, prepared)
    specification, datasets = load_panels(manifest, prepared)
    validate_selection_origin_minima(specification, datasets, frozen)
    jobs = [
        job
        for partition in PARTITIONS
        for job in forecast_jobs(specification, datasets, frozen, partition)
    ]
    keys = [
        forecast_job_key(
            job.dataset, job.partition, job.origin.isoformat(), job.series_ids
        )
        for job in jobs
    ]
    if len(set(keys)) != len(keys):
        raise ValueError("frozen replay contains duplicate dataset-origin jobs")
    return frozen, jobs, keys


def read_completed_records(path: Path, expected: set[str]) -> dict[str, dict]:
    """Read a finished checkpoint without truncating or appending to it."""
    records = {}
    with path.open("rb") as stream:
        for raw in stream:
            if not raw.endswith(b"\n"):
                raise ValueError("source checkpoint ends with a partial record")
            record = json.loads(raw)
            key = record["job_key"]
            if key not in expected or key in records:
                raise ValueError(
                    "source checkpoint job keys do not match the frozen run"
                )
            if record["artifact"]["split"] not in PARTITIONS:
                raise ValueError("source checkpoint contains a reserved holdout row")
            records[key] = record
    return records


def build_checkpoint(
    *,
    manifest: Path,
    prepared: Path,
    split_file: Path,
    source_directory: Path,
    output: Path,
    limit: int | None = None,
) -> tuple[dict, list[dict]]:
    """Write the phase 4 checkpoint; return the frozen split and records in job order."""
    frozen, jobs, keys = frozen_jobs(manifest, prepared, split_file)
    recorded = json.loads((source_directory / "forecast_checkpoint.json").read_text())
    providers = _providers()
    current = _checkpoint_identity(manifest, prepared, frozen, 1, providers)
    differences = _differences(recorded["identity"], current)
    expected = [f".source_sha256.{CLASSICAL_SOURCE}"]
    if differences != expected:
        raise ValueError(f"identity differs beyond classical.py: {differences}")
    source = read_completed_records(
        source_directory / "forecast_checkpoint.jsonl", set(keys)
    )
    if not set(keys) <= set(source):
        raise ValueError("source checkpoint does not cover every frozen job")
    if limit is not None:
        jobs, keys = jobs[:limit], keys[:limit]
    identity = {
        **current,
        "phase4_reuse": {
            "source_checkpoint_directory": source_directory.as_posix(),
            "source_meta_sha256": digest(source_directory / "forecast_checkpoint.json"),
            "source_records_sha256": digest(
                source_directory / "forecast_checkpoint.jsonl"
            ),
            "source_classical_sha256": recorded["identity"]["source_sha256"][
                CLASSICAL_SOURCE
            ],
            "reused_providers": list(REUSED_PROVIDERS),
            "recomputed_providers": list(RECOMPUTED_PROVIDERS),
        },
    }
    checkpoint = ForecastCheckpoint(output, identity, set(keys))
    for job, key in zip(jobs, keys, strict=True):
        if key in checkpoint.records:
            continue
        record = copy.deepcopy(source[key])
        request = request_for(job)
        for name in RECOMPUTED_PROVIDERS:
            member_request = _member_request(name, request, job.period, None)
            started = perf_counter()
            result = providers[name].forecast(member_request)
            elapsed = perf_counter() - started
            if (
                result.series_ids != job.series_ids
                or result.timestamps != job.targets
                or result.units != (job.unit,) * len(job.series)
                or result.point is None
            ):
                raise ValueError(f"misaligned {name} forecast for {job.dataset}")
            record["artifact"]["forecasts"][name] = result.model_dump(mode="json")
            record["latency_seconds"][name] = elapsed
        record["job_key"] = key
        record["recomputed_providers"] = list(RECOMPUTED_PROVIDERS)
        checkpoint.append(record)
    return frozen, [checkpoint.records[key] for key in keys]


def write_reusable_artifacts(
    output: Path, records: list[dict], manifest: Path, frozen: dict
) -> None:
    """Write forecast_artifacts.jsonl and run.json in the layout pipeline_ablation reuses."""
    path = output / "forecast_artifacts.jsonl"
    with path.open("w") as stream:
        for record in records:
            stream.write(
                json.dumps(record["artifact"], sort_keys=True, allow_nan=False) + "\n"
            )
    write_json(
        output / "run.json",
        {
            "schema_version": 1,
            "replicate": 1,
            "manifest_sha256": digest(manifest),
            "split_sha256": frozen["split_sha256"],
            "artifact_sha256": digest(path),
            "artifact_rows": len(records),
            "resumed_origin_count": 0,
            "partitions_scored": list(PARTITIONS),
            "holdout_forecasts": 0,
            "unavailable_optional": frozen.get("unavailable_optional", []),
            "runtime": {"python": sys.version, "platform": platform.platform()},
            "phase4_checkpoint": "forecast_checkpoint.jsonl",
        },
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--split-file", type=Path, required=True)
    parser.add_argument("--source-directory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, help="smoke test: first N jobs only")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    frozen, records = build_checkpoint(
        manifest=args.manifest,
        prepared=args.prepared,
        split_file=args.split_file,
        source_directory=args.source_directory,
        output=args.output,
        limit=args.limit,
    )
    if args.limit is None:
        write_reusable_artifacts(args.output, records, args.manifest, frozen)
    print(json.dumps({"records": len(records), "output": args.output.as_posix()}))


if __name__ == "__main__":
    main()
