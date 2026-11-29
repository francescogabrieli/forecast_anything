"""Evaluate the final holdout once, under benchmarks/v1-holdout-protocol.md.

This is the only code path that forecasts final-partition origins. It refuses
to run without explicit approval, with a protocol that differs from the one
recorded here, or when a report already exists. A crashed run resumes from its
checkpoint only with an identical identity, so it stays a single evaluation.

    FORECAST_ANYTHING_V1_HOLDOUT_APPROVED=1 \\
    FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED=1 \\
    FORECAST_ANYTHING_TIMESTRAL_123M_WEIGHTS_APPROVED=1 HF_HUB_OFFLINE=1 \\
    uv run --locked --extra dev --extra mcp --extra statistical --extra timestral \\
      python -m benchmarks.v1_holdout --consume-final-holdout --output .local/v1-holdout
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from time import perf_counter

from .phase1b_checkpoint import ForecastCheckpoint, forecast_job_key
from .phase1b_data import _partition_jobs, load_panels, outcomes_for, request_for
from .phase1b_m5_features import M5FeatureContext, _target_end
from .phase1b_prepare import prepare_phase1b
from .phase1b_runner import (
    PROVIDERS,
    _checkpoint_identity,
    _known_values,
    _member_request,
    _providers,
    _series_context,
)
from .phase1b_splits import validate_frozen_phase1b
from .prepare import digest, write_json
from .v1_holdout_report import PRIMARY, evaluate, render_markdown

ROOT = Path(__file__).resolve().parents[1]
PROTOCOL = ROOT / "benchmarks" / "v1-holdout-protocol.md"
PROTOCOL_SHA256 = "9589a95744ebdb20b3a0c72b1c2d81f7703ab70bf715ee5034c541cfd329a55b"
APPROVAL = "FORECAST_ANYTHING_V1_HOLDOUT_APPROVED"
REPORT = "v1-holdout-report.json"
RESULTS = "v1-holdout-results.md"


class HoldoutRefused(RuntimeError):
    """The run would break the protocol; nothing was forecast."""


def protocol_sha256(path: Path = PROTOCOL) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def check_preconditions(output: Path, *, consume: bool, protocol: Path = PROTOCOL):
    """Every refusal happens before data, models or the final split are read."""
    if not consume:
        raise HoldoutRefused("pass --consume-final-holdout to evaluate the holdout")
    if os.environ.get(APPROVAL) != "1":
        raise HoldoutRefused(f"set {APPROVAL}=1 to approve the single evaluation")
    actual = protocol_sha256(protocol)
    if actual != PROTOCOL_SHA256:
        raise HoldoutRefused(
            f"protocol hash {actual} differs from the recorded {PROTOCOL_SHA256}"
        )
    if (Path(output) / REPORT).exists():
        raise HoldoutRefused("the holdout has already been evaluated in this output")
    return actual


def final_jobs(specification, datasets, frozen):
    jobs = [
        job
        for job in _partition_jobs(specification, datasets, frozen, "final")
        if job.dataset in PRIMARY
    ]
    keys = [
        forecast_job_key(job.dataset, "final", job.origin.isoformat(), job.series_ids)
        for job in jobs
    ]
    if len(set(keys)) != len(keys):
        raise ValueError("final holdout contains duplicate dataset-origin jobs")
    return jobs, keys


def forecast_jobs(jobs, keys, providers, checkpoint, specification, m5_features):
    artifacts = []
    for index, (job, key) in enumerate(zip(jobs, keys, strict=True), start=1):
        record = checkpoint.records.get(key)
        if record is None:
            known = (
                m5_features.known_future(job)
                if job.dataset == "m5_hierarchy" and m5_features is not None
                else None
            )
            request = request_for(job, known)
            _histories, actuals, actual_available = outcomes_for(job)
            forecasts, latency = {}, {}
            for name in PROVIDERS:
                started = perf_counter()
                result = providers[name].forecast(
                    _member_request(name, request, job.period, known)
                )
                latency[name] = perf_counter() - started
                if (
                    result.series_ids != job.series_ids
                    or result.timestamps != job.targets
                    or result.point is None
                ):
                    raise ValueError(f"misaligned {name} forecast for {job.dataset}")
                forecasts[name] = result.model_dump(mode="json")
            config = specification["datasets"][job.dataset]
            record = {
                "job_key": key,
                "latency_seconds": latency,
                "artifact": {
                    "dataset": job.dataset,
                    "domain": job.domain,
                    "split": "final",
                    "origin": job.origin.isoformat(),
                    "target_times": [value.isoformat() for value in job.targets],
                    "series_ids": list(job.series_ids),
                    "horizon": job.horizon,
                    "period": job.period,
                    "stride": config.get("final_stride", config["origin_stride"]),
                    "frequency": job.frequency,
                    "actual": [list(row) for row in actuals],
                    "actual_available_at": [
                        [value.isoformat() for value in row] for row in actual_available
                    ],
                    "series_context": _series_context(job),
                    "known_future": _known_values(known),
                    "forecasts": forecasts,
                },
            }
            checkpoint.append(record)
        artifacts.append(record["artifact"])
        if index == 1 or index % 10 == 0 or index == len(jobs):
            print(f"v1 holdout {index}/{len(jobs)} jobs", file=sys.stderr, flush=True)
    return artifacts


def _git_head() -> str:
    try:
        return subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def run(args) -> dict:
    output = Path(args.output)
    protocol_hash = check_preconditions(output, consume=args.consume_final_holdout)
    # Development data stop at the last selection target. Materialize the
    # primary datasets through their final targets, in this run's directory
    # only; the frozen split then confirms the calendars are unchanged.
    prepared = output / "data"
    prepare_phase1b(
        args.manifest,
        args.source_directory,
        prepared,
        split_file=args.split_file,
        final_datasets=frozenset(PRIMARY),
    )
    frozen = validate_frozen_phase1b(args.split_file, args.manifest, prepared)
    specification, datasets = load_panels(args.manifest, prepared)
    datasets = {name: panels for name, panels in datasets.items() if name in PRIMARY}
    jobs, keys = final_jobs(specification, datasets, frozen)
    providers = _providers()
    identity = {
        **_checkpoint_identity(args.manifest, prepared, frozen, 1, providers),
        "protocol_sha256": protocol_hash,
        "evaluation_source_sha256": {
            name: digest(ROOT / "benchmarks" / name)
            for name in ("v1_holdout.py", "v1_holdout_report.py", "phase1b_scoring.py")
        },
    }
    checkpoint = ForecastCheckpoint(output, identity, set(keys), splits=("final",))
    if any(key not in checkpoint.records for key in keys):
        for name in ("timestral_28m", "timestral_123m"):
            providers[name].verify_cached_model()
    m5_features = None
    if any(job.dataset == "m5_hierarchy" for job in jobs):
        through = _target_end(specification, frozen, "final")
        m5_features = M5FeatureContext.load(
            args.manifest, args.source_directory, through
        )
    artifacts = forecast_jobs(
        jobs, keys, providers, checkpoint, specification, m5_features
    )
    report = evaluate(artifacts)
    report["identity"] = {**identity, "git_head": _git_head()}
    write_json(output / REPORT, report)
    (output / RESULTS).write_text(render_markdown(report, report["identity"]))
    return report


def _parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--consume-final-holdout", action="store_true")
    parser.add_argument(
        "--manifest", type=Path, default=Path("benchmarks/phase1c-manifest.yaml")
    )
    parser.add_argument("--source-directory", type=Path, default=Path(".local/data"))
    parser.add_argument(
        "--split-file", type=Path, default=Path("benchmarks/splits/phase1c.json")
    )
    parser.add_argument("--output", type=Path, default=Path(".local/v1-holdout"))
    return parser


def main() -> int:
    try:
        report = run(_parser().parse_args())
    except HoldoutRefused as error:
        print(json.dumps({"refused": str(error)}), file=sys.stderr)
        return 2
    print(json.dumps({"passed": report["passed"], "primary": report["primary"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
