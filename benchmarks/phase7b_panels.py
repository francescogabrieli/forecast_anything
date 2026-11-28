"""Phase 7b runner: timestral_123m forecasts on historical origins, with a resumable checkpoint.

Each record keeps the median and point forecast, the actuals of the horizon targets and
the latest availability of those targets. The C1 panels are built from these records.
The checkpoint is append-only JSON lines: one identity header, then one line per origin
call. Resuming verifies the identity of the inputs and never duplicates a call.

Run (the Timestral extra and both weight approvals are required):
  FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED=1 FORECAST_ANYTHING_TIMESTRAL_123M_WEIGHTS_APPROVED=1 \
  uv run --locked --no-sync --extra dev --extra mcp --extra statistical --extra timestral \
  python -m benchmarks.phase7b_panels --output .local/phase1c/phase7b-panels
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

from .phase1b_data import load_panels
from .phase1b_m5_features import M5FeatureContext, selection_target_end
from .phase1b_runner import _providers
from .phase1b_splits import validate_frozen_phase1b
from .phase7b_origins import MODEL, calls_digest, enumerate_origins, model_request
from .prepare import digest

CHECKPOINT = "checkpoint.jsonl"


def _identity(
    manifest: Path, prepared: Path, frozen: dict, calls, revision: str
) -> dict:
    return {
        "schema": "phase7b-timestral-panels-v1",
        "manifest_sha256": digest(manifest),
        "split_sha256": frozen["split_sha256"],
        "preparation_sha256": digest(prepared / "preparation.json"),
        "model": MODEL,
        "model_provider_revision": revision,
        "calls": len(calls),
        "calls_sha256": calls_digest(calls),
        "request": "request_for + _member_request (options {}); M5 origins carry the cov_v1 known future of M5FeatureContext, other datasets none",
    }


def _read_checkpoint(path: Path, identity: dict) -> dict[str, dict]:
    """Load completed records; truncate a partial trailing line; reject a foreign identity."""
    if not path.exists():
        return {}
    raw = path.read_bytes()
    complete = (
        raw[: raw.rfind(b"\n") + 1] if raw.endswith(b"\n") or b"\n" in raw else b""
    )
    if complete != raw:
        with path.open("r+b") as stream:
            stream.truncate(len(complete))
    done: dict[str, dict] = {}
    lines = complete.decode().splitlines()
    if not lines:
        return {}
    header = json.loads(lines[0])
    if header.get("type") != "header" or header.get("identity") != identity:
        raise ValueError(
            "checkpoint identity differs from the current inputs; refusing to resume"
        )
    for line in lines[1:]:
        record = json.loads(line)
        if record["key"] in done:
            raise ValueError("checkpoint contains a duplicated origin call")
        done[record["key"]] = record
    return done


def _record(call, result, elapsed_ms: float) -> dict:
    job = call.job
    if tuple(result.timestamps) != tuple(job.targets):
        raise ValueError("model timestamps differ from the origin targets")
    panels = {panel.series_id: panel for panel in job.series}
    index_of = {
        panel.series_id: panel.timestamps.index(job.origin) for panel in job.series
    }
    actual, available = [], []
    for series_id in result.series_ids:
        panel = panels[series_id]
        start = index_of[series_id] + 1
        stop = start + job.horizon
        values = panel.values[start:stop]
        if any(value is None for value in values):
            raise ValueError("a retained origin has a missing target")
        if panel.timestamps[stop - 1] > call.selection_end:
            raise ValueError(
                "a historical target falls outside the selection partition"
            )
        actual.append([float(value) for value in values])
        available.append(max(panel.available_at[start:stop]).isoformat())
    return {
        "key": call.key,
        "dataset": call.dataset,
        "domain": call.domain,
        "origin": job.origin.isoformat(),
        "series_ids": list(result.series_ids),
        "targets": [target.isoformat() for target in job.targets],
        "selection_end": call.selection_end.isoformat(),
        "median": [list(map(float, row)) for row in result.quantiles["0.5"]],
        "point": [list(map(float, row)) for row in result.point],
        "actual": actual,
        "target_available": available,
        "latency_ms": round(elapsed_ms, 3),
    }


def run(
    manifest: Path,
    prepared: Path,
    split_file: Path,
    output: Path,
    source_directory: Path,
    limit: int | None = None,
) -> dict:
    frozen = validate_frozen_phase1b(split_file, manifest, prepared)
    specification, datasets = load_panels(manifest, prepared)
    split = json.loads(split_file.read_text())
    calls = enumerate_origins(specification, datasets, split)
    m5_context = M5FeatureContext.load(
        manifest, source_directory, selection_target_end(specification, frozen)
    )
    if limit is not None:
        calls = calls[:limit]
    providers = _providers()
    model = providers[MODEL]
    identity = _identity(
        manifest, prepared, frozen, calls, model.capabilities().provider_revision
    )
    output.mkdir(parents=True, exist_ok=True)
    path = output / CHECKPOINT
    done = _read_checkpoint(path, identity)
    if not path.exists() or path.stat().st_size == 0:
        with path.open("w") as stream:
            stream.write(
                json.dumps({"type": "header", "identity": identity}, sort_keys=True)
                + "\n"
            )
    started = time.perf_counter()
    computed = 0
    with path.open("a") as stream:
        for call in calls:
            if call.key in done:
                continue
            request = model_request(call, m5_context)
            begin = time.perf_counter()
            result = model.forecast(request)
            elapsed = (time.perf_counter() - begin) * 1000.0
            record = _record(call, result, elapsed)
            stream.write(json.dumps(record, sort_keys=True) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
            computed += 1
            if computed % 200 == 0:
                print(
                    json.dumps(
                        {
                            "computed": computed,
                            "remaining": len(calls) - len(done) - computed,
                            "seconds": round(time.perf_counter() - started, 1),
                        }
                    ),
                    flush=True,
                )
    summary = {
        "calls": len(calls),
        "already_done": len(done),
        "computed_now": computed,
        "wall_seconds": round(time.perf_counter() - started, 1),
    }
    print(json.dumps(summary, sort_keys=True), flush=True)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest", type=Path, default=Path("benchmarks/phase1c-manifest.yaml")
    )
    parser.add_argument("--prepared", type=Path, default=Path(".local/phase1c/data"))
    parser.add_argument(
        "--split-file", type=Path, default=Path("benchmarks/splits/phase1c.json")
    )
    parser.add_argument("--source-directory", type=Path, default=Path("../../data"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument(
        "--limit", type=int, default=None, help="smoke test: first N calls only"
    )
    arguments = parser.parse_args()
    run(
        arguments.manifest,
        arguments.prepared,
        arguments.split_file,
        arguments.output,
        arguments.source_directory,
        arguments.limit,
    )


if __name__ == "__main__":
    main()
