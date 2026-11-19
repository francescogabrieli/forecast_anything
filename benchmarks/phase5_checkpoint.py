"""Phase 5 checkpoint: covariate Timestral forecasts added to the frozen phase 4 replay.

Every forecast of the phase 4 checkpoint is reused unchanged. Only the Timestral
covariate variants are computed on the frozen exploration and selection origins:
- M5 hierarchy: nocov and cov_v2 for 28M and 123M (cov_v1 is the existing timestral_28m/123m);
- energy: cov_v2 for 28M and 123M (nocov is the existing timestral_28m/123m);
- Wikipedia: cov_v2 for 28M and 123M (nocov is the existing timestral_28m/123m).
The identity records the phase 4 provenance, the reuse, and the covariate definitions.
The phase 4 identity must match this code exactly, otherwise the build stops.
"""

from __future__ import annotations

import argparse
import copy
import json
import platform
import sys
from pathlib import Path
from time import perf_counter

from .phase1b_checkpoint import ForecastCheckpoint
from .phase1b_data import request_for
from .phase1b_m5_features import M5FeatureContext, selection_target_end
from .phase1b_runner import _checkpoint_identity, _member_request, _providers
from .phase4_checkpoint import (
    PARTITIONS,
    frozen_jobs,
    read_completed_records,
)
from .phase5_covariates import channel_ids, kind_of, known_future_for, provider_names
from .phase5_equivalence import (
    classify_differences,
    equivalence_record,
    verify_equivalence_replay,
)
from .prepare import digest, load_manifest, write_json

REUSED_FROM_PHASE4 = (
    "seasonal_naive",
    "ets",
    "theta",
    "autoarima",
    "timestral_28m",
    "timestral_123m",
)


def _identity(
    current, recorded, source_directory, source_checkpoint, plan, equivalence, replay
):
    return {
        **current,
        "declared_equivalences": equivalence,
        "equivalence_replay": replay,
        "phase5_reuse": {
            "source_checkpoint_directory": source_checkpoint.as_posix(),
            "source_meta_sha256": digest(
                source_checkpoint / "forecast_checkpoint.json"
            ),
            "source_records_sha256": digest(
                source_checkpoint / "forecast_checkpoint.jsonl"
            ),
            "source_phase4_reuse": recorded["identity"]["phase4_reuse"],
            "reused_providers": list(REUSED_FROM_PHASE4),
            "new_providers": plan,
            "covariate_channels": {
                dataset: {
                    kind: list(channel_ids(dataset, kind))
                    for kind in ("nocov", "cov_v2")
                }
                for dataset in ("m5_hierarchy", "energy_active", "wikipedia")
            },
            "source_directory_m5": (source_directory / "m5").as_posix(),
        },
    }


def build_checkpoint(
    *,
    manifest: Path,
    prepared: Path,
    split_file: Path,
    source_checkpoint: Path,
    source_directory: Path,
    output: Path,
    limit: int | None = None,
) -> tuple[dict, list[dict]]:
    """Write the phase 5 checkpoint; return the frozen split and records in job order."""
    frozen, jobs, keys = frozen_jobs(manifest, prepared, split_file)
    recorded = json.loads((source_checkpoint / "forecast_checkpoint.json").read_text())
    providers = _providers()
    current = _checkpoint_identity(manifest, prepared, frozen, 1, providers)
    recorded_identity = {
        key: value
        for key, value in recorded["identity"].items()
        if key != "phase4_reuse"
    }
    accepted, blocking = classify_differences(recorded_identity, current)
    if blocking:
        raise ValueError(f"phase 4 identity does not match this code: {blocking}")
    source = read_completed_records(
        source_checkpoint / "forecast_checkpoint.jsonl", set(keys)
    )
    if not set(keys) <= set(source):
        raise ValueError("phase 4 checkpoint does not cover every frozen job")
    equivalence, replay = [], None
    if accepted:
        replay = verify_equivalence_replay(keys, jobs, source, providers)
        equivalence = equivalence_record()
    plan = {
        dataset: list(provider_names(dataset))
        for dataset in sorted({job.dataset for job in jobs})
    }
    context = None
    if any(
        provider_names(job.dataset) and job.dataset == "m5_hierarchy" for job in jobs
    ):
        specification = load_manifest(manifest)
        context = M5FeatureContext.load(
            manifest, source_directory, selection_target_end(specification, frozen)
        )
    if limit is not None:
        jobs, keys = jobs[:limit], keys[:limit]
    checkpoint = ForecastCheckpoint(
        output,
        _identity(
            current,
            recorded,
            source_directory,
            source_checkpoint,
            plan,
            equivalence,
            replay,
        ),
        set(keys),
    )
    for job, key in zip(jobs, keys, strict=True):
        if key in checkpoint.records:
            continue
        record = copy.deepcopy(source[key])
        names = provider_names(job.dataset)
        if names:
            request = request_for(job, None)
            for name in names:
                model, kind = kind_of(name)
                known = known_future_for(kind, job, request, context)
                member_request = _member_request(model, request, job.period, known)
                started = perf_counter()
                result = providers[model].forecast(member_request)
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
            record["phase5_providers"] = list(names)
        record["job_key"] = key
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
            "phase5_checkpoint": "forecast_checkpoint.jsonl",
        },
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--prepared", type=Path, required=True)
    parser.add_argument("--split-file", type=Path, required=True)
    parser.add_argument("--source-checkpoint", type=Path, required=True)
    parser.add_argument("--source-directory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, help="smoke test: first N jobs only")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    frozen, records = build_checkpoint(
        manifest=args.manifest,
        prepared=args.prepared,
        split_file=args.split_file,
        source_checkpoint=args.source_checkpoint,
        source_directory=args.source_directory,
        output=args.output,
        limit=args.limit,
    )
    if args.limit is None:
        write_reusable_artifacts(args.output, records, args.manifest, frozen)
    print(json.dumps({"records": len(records), "output": args.output.as_posix()}))


if __name__ == "__main__":
    main()
