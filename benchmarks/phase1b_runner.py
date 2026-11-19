"""Run registered Phase 1b providers on the frozen development partitions."""

from __future__ import annotations

import json
import os
import platform
import resource
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from time import perf_counter

from forecast_anything.contracts import DomainError
from forecast_anything.providers.baseline import SeasonalNaiveProvider
from forecast_anything.providers.classical import (
    AutoARIMAProvider,
    ETSProvider,
    ThetaProvider,
)
from forecast_anything.providers.configuration import pinned_timestral_provider

from .phase1b_checkpoint import ForecastCheckpoint, forecast_job_key
from .phase1b_data import (
    forecast_jobs,
    load_panels,
    outcomes_for,
    request_for,
    validate_selection_origin_minima,
)
from .phase1b_m5_features import (
    M5FeatureContext,
    selection_target_end,
)
from .phase1b_splits import validate_frozen_phase1b
from .prepare import digest, write_json

PROVIDERS = (
    "seasonal_naive",
    "ets",
    "theta",
    "autoarima",
    "timestral_28m",
    "timestral_123m",
)
APPROVALS = {
    "timestral_28m": "FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED",
    "timestral_123m": "FORECAST_ANYTHING_TIMESTRAL_123M_WEIGHTS_APPROVED",
}


def _peak_rss_bytes() -> int:
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return int(value if sys.platform == "darwin" else value * 1024)


def _require_statistical_extra() -> None:
    try:
        import statsforecast  # noqa: F401
    except ImportError as error:
        raise DomainError(
            "statistical_dependency_missing", {"extra": "statistical"}
        ) from error


def _providers():
    for name, variable in APPROVALS.items():
        if os.environ.get(variable) != "1":
            raise DomainError(
                "timestral_weights_not_approved",
                {"provider_id": name, "required_environment_variable": variable},
            )
    _require_statistical_extra()
    providers = {
        "seasonal_naive": SeasonalNaiveProvider(1),
        "ets": ETSProvider(),
        "theta": ThetaProvider(),
        "autoarima": AutoARIMAProvider(),
        "timestral_28m": pinned_timestral_provider("28m"),
        "timestral_123m": pinned_timestral_provider("123m"),
    }
    try:
        import torch

        torch.set_num_threads(4)
    except ImportError:
        pass
    return providers


def _known_values(snapshot):
    if snapshot is None:
        return {}
    result = {}
    for row in snapshot.observations:
        result.setdefault(row.event_time.isoformat(), {})[row.series_id] = row.value
    return result


def _series_context(job):
    contexts = {}
    for panel in job.series:
        index = panel.timestamps.index(job.origin)
        start = panel.history_start(index, job.origin)
        history = [
            value for value in panel.values[start : index + 1] if value is not None
        ]
        scale = None
        if len(history) > job.period:
            scale = statistics.fmean(
                abs(history[offset] - history[offset - job.period])
                for offset in range(job.period, len(history))
            )
        first = max(start, index - 27)
        contexts[panel.series_id] = {
            "history_scale": scale,
            "recent_history": [
                {
                    "event_time": panel.timestamps[offset].isoformat(),
                    "available_at": panel.available_at[offset].isoformat(),
                    "value": panel.values[offset],
                    "unit": panel.unit,
                }
                for offset in range(first, index + 1)
            ],
        }
    return contexts


def _member_request(provider, request, period, known_future):
    options = (
        {"period": period}
        if provider in {"seasonal_naive", "ets", "theta", "autoarima"}
        else {}
    )
    return request.model_copy(
        update={
            "options": options,
            "known_future": known_future if provider.startswith("timestral_") else None,
        }
    )


def _checkpoint_identity(manifest, prepared, frozen, replicate, providers):
    root = Path(__file__).resolve().parents[1]
    source_paths = (
        Path(__file__).resolve(),
        Path(__file__).with_name("phase1b_checkpoint.py").resolve(),
        Path(__file__).with_name("phase1b_data.py").resolve(),
        Path(__file__).with_name("phase1b_m5_features.py").resolve(),
        root / "src/forecast_anything/providers/baseline.py",
        root / "src/forecast_anything/providers/classical.py",
        root / "src/forecast_anything/providers/classical_statsforecast.py",
        root / "src/forecast_anything/providers/configuration.py",
        root / "src/forecast_anything/providers/timestral.py",
        root / "uv.lock",
    )
    return {
        "manifest_sha256": digest(manifest),
        "split_sha256": frozen["split_sha256"],
        "replicate": replicate,
        "python": sys.version,
        "platform": platform.platform(),
        "providers": {
            name: providers[name].capabilities().provider_revision for name in PROVIDERS
        },
        "preparation_sha256": digest(Path(prepared) / "preparation.json"),
        "prepared_data_sha256": {
            path.name: digest(path) for path in sorted(Path(prepared).glob("*.csv"))
        },
        "source_sha256": {
            path.relative_to(root).as_posix(): digest(path) for path in source_paths
        },
    }


def run_forecast_replay(
    manifest: Path,
    prepared: Path,
    source_directory: Path,
    split_file: Path,
    output: Path,
    *,
    replicate: int,
) -> dict:
    """Validate the frozen split before model loading; never materialize final jobs."""
    manifest, prepared = Path(manifest), Path(prepared)
    source_directory, split_file, output = (
        Path(source_directory),
        Path(split_file),
        Path(output),
    )
    frozen = validate_frozen_phase1b(split_file, manifest, prepared)
    specification, datasets = load_panels(manifest, prepared)
    validate_selection_origin_minima(specification, datasets, frozen)
    jobs = [
        job
        for partition in ("exploration", "selection")
        for job in forecast_jobs(specification, datasets, frozen, partition)
    ]
    job_keys = [
        forecast_job_key(
            job.dataset, job.partition, job.origin.isoformat(), job.series_ids
        )
        for job in jobs
    ]
    if len(set(job_keys)) != len(job_keys):
        raise ValueError("frozen replay contains duplicate dataset-origin jobs")
    providers = _providers()
    checkpoint = ForecastCheckpoint(
        output,
        _checkpoint_identity(manifest, prepared, frozen, replicate, providers),
        set(job_keys),
    )
    resumed_count = len(checkpoint.records)
    missing = [
        job
        for job, key in zip(jobs, job_keys, strict=True)
        if key not in checkpoint.records
    ]
    load_seconds = {}
    if missing:
        for name in ("timestral_28m", "timestral_123m"):
            start = perf_counter()
            providers[name].verify_cached_model()
            load_seconds[name] = perf_counter() - start
    else:
        load_seconds = {"timestral_28m": 0.0, "timestral_123m": 0.0}
    m5_features = None
    if any(job.dataset == "m5_hierarchy" for job in missing):
        m5_through = selection_target_end(specification, frozen)
        m5_features = M5FeatureContext.load(manifest, source_directory, m5_through)
    calls = {name: [] for name in PROVIDERS}
    latencies = defaultdict(list)
    artifacts = []
    previous_group = None
    for index, (job, key) in enumerate(zip(jobs, job_keys, strict=True), start=1):
        record = checkpoint.records.get(key)
        if record is None:
            known = (
                m5_features.known_future(job) if job.dataset == "m5_hierarchy" else None
            )
            request = request_for(job, known)
            _histories, actuals, actual_available = outcomes_for(job)
            forecasts = {}
            elapsed_by_provider = {}
            cpu_before = resource.getrusage(resource.RUSAGE_SELF)
            for name in PROVIDERS:
                member_request = _member_request(name, request, job.period, known)
                started = perf_counter()
                result = providers[name].forecast(member_request)
                elapsed = perf_counter() - started
                elapsed_by_provider[name] = elapsed
                if (
                    result.series_ids != job.series_ids
                    or result.timestamps != job.targets
                    or result.units != (job.unit,) * len(job.series)
                    or result.point is None
                ):
                    raise ValueError(f"misaligned {name} forecast for {job.dataset}")
                forecasts[name] = result.model_dump(mode="json")
            cpu_after = resource.getrusage(resource.RUSAGE_SELF)
            artifact = {
                "dataset": job.dataset,
                "domain": job.domain,
                "split": job.partition,
                "origin": job.origin.isoformat(),
                "target_times": [value.isoformat() for value in job.targets],
                "series_ids": list(job.series_ids),
                "horizon": job.horizon,
                "period": job.period,
                "stride": specification["datasets"][job.dataset].get(
                    f"{job.partition}_stride",
                    specification["datasets"][job.dataset]["origin_stride"],
                ),
                "frequency": job.frequency,
                "actual": [list(row) for row in actuals],
                "actual_available_at": [
                    [value.isoformat() for value in row] for row in actual_available
                ],
                "series_context": _series_context(job),
                "known_future": _known_values(known),
                "forecasts": forecasts,
            }
            record = {
                "job_key": key,
                "artifact": artifact,
                "latency_seconds": elapsed_by_provider,
                "process_cpu_seconds": {
                    "user": cpu_after.ru_utime - cpu_before.ru_utime,
                    "system": cpu_after.ru_stime - cpu_before.ru_stime,
                },
                "peak_rss_bytes": _peak_rss_bytes(),
            }
            checkpoint.append(record)
        artifact = record["artifact"]
        artifacts.append(artifact)
        for name in PROVIDERS:
            elapsed = record["latency_seconds"][name]
            calls[name].append(elapsed)
            latencies[(job.dataset, name, job.partition)].append(elapsed * 1000)
        group = (job.dataset, job.partition)
        if index == 1 or index % 10 == 0 or group != previous_group:
            print(
                f"phase1c replay {index}/{len(jobs)} jobs: "
                f"{job.dataset}/{job.partition} (resumed={resumed_count})",
                file=sys.stderr,
                flush=True,
            )
        previous_group = group

    if any(row["split"] not in {"exploration", "selection"} for row in artifacts):
        raise ValueError("forecast artifact includes a reserved holdout row")
    artifact_path = output / "forecast_artifacts.jsonl"
    with artifact_path.open("w") as stream:
        for row in artifacts:
            stream.write(json.dumps(row, sort_keys=True, allow_nan=False) + "\n")
    usage = resource.getrusage(resource.RUSAGE_SELF)
    performance = {
        "execution_device": "cpu",
        "latency_scope": "provider forecast call; excludes input preparation and scoring",
        "memory_scope": "process peak RSS; includes preparation, inference, and replay artifacts",
        "peak_rss_bytes": max(
            [_peak_rss_bytes()]
            + [record["peak_rss_bytes"] for record in checkpoint.records.values()]
        ),
        "resumed_origin_count": resumed_count,
        "provider_job_cpu_seconds": {
            name: sum(
                record["process_cpu_seconds"][name]
                for record in checkpoint.records.values()
            )
            for name in ("user", "system")
        },
        "process_cpu_seconds": {
            "user": usage.ru_utime,
            "system": usage.ru_stime,
        },
        "load_seconds": load_seconds,
        "origins": [
            {
                "dataset": dataset,
                "provider": provider,
                "split": partition,
                "count": len(values),
                "mean_ms": statistics.fmean(values),
                "median_ms": statistics.median(values),
                "p95_ms": sorted(values)[int(0.95 * (len(values) - 1))],
                "max_ms": max(values),
                "process_peak_rss_bytes": _peak_rss_bytes(),
            }
            for (dataset, provider, partition), values in sorted(latencies.items())
        ],
        "providers": {
            name: {
                "calls": len(values),
                "median_latency_ms": 1000 * statistics.median(values)
                if values
                else None,
                "p95_latency_ms": 1000 * sorted(values)[int(0.95 * (len(values) - 1))]
                if values
                else None,
                "total_seconds": sum(values),
            }
            for name, values in calls.items()
        },
    }
    run = {
        "schema_version": 1,
        "replicate": replicate,
        "manifest_sha256": digest(manifest),
        "split_sha256": frozen["split_sha256"],
        "artifact_sha256": digest(artifact_path),
        "artifact_rows": len(artifacts),
        "resumed_origin_count": resumed_count,
        "partitions_scored": ["exploration", "selection"],
        "holdout_forecasts": 0,
        "unavailable_optional": frozen.get("unavailable_optional", []),
        "runtime": {"python": sys.version, "platform": platform.platform()},
    }
    write_json(output / "performance.json", performance)
    write_json(output / "run.json", run)
    return run
