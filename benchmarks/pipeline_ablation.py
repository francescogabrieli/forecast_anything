"""Run the frozen Phase 1b multi-series pipeline ablation twice for stability."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from pathlib import Path

from forecast_anything.contracts import DomainError

from .phase1b_pipeline import build_ablation, stable_projection
from .phase1b_runner import run_forecast_replay
from .phase1b_splits import validate_frozen_phase1b
from .phase4_report import phase4_report
from .phase5_report import phase5_report
from .phase6_report import phase6_report
from .prepare import digest, write_json


def _read_artifacts(path):
    with path.open() as stream:
        return [json.loads(line) for line in stream if line.strip()]


def _load_reusable_artifacts(args):
    artifact_path = args.reuse_artifacts
    frozen = validate_frozen_phase1b(args.split_file, args.manifest, args.prepared)
    metadata = json.loads((artifact_path.parent / "run.json").read_text())
    if (
        metadata.get("replicate") != args.replicate
        or metadata.get("manifest_sha256") != digest(args.manifest)
        or metadata.get("split_sha256") != frozen["split_sha256"]
        or metadata.get("artifact_sha256") != digest(artifact_path)
        or metadata.get("partitions_scored") != ["exploration", "selection"]
        or metadata.get("holdout_forecasts") != 0
    ):
        raise ValueError("reusable artifacts do not match the frozen development run")
    artifacts = _read_artifacts(artifact_path)
    if (
        len(artifacts) != metadata.get("artifact_rows")
        or not artifacts
        or any(
            row.get("split") not in {"exploration", "selection"} for row in artifacts
        )
    ):
        raise ValueError("reusable artifacts contain invalid or reserved rows")
    return metadata, artifacts


def _write_jsonl(path, rows):
    with path.open("w") as stream:
        for row in rows:
            stream.write(json.dumps(row, sort_keys=True, allow_nan=False) + "\n")


def _serial_summary(summary):
    return [
        {"domain": key[0], "horizon": key[1], "provider": key[2], **value}
        for key, value in sorted(summary.items())
    ]


def _ablation_table(path, summary):
    rows = _serial_summary(summary)
    fields = sorted({field for row in rows for field in row})
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _m5_residual_series_mae(origin_scores):
    """Macro-average selection MAE per M5 hierarchy series before and after Ridge."""
    models = {
        "timestral_28m": ("ensemble_timestral_28m", "pipeline_timestral_28m_residual"),
        "timestral_123m": (
            "ensemble_timestral_123m",
            "pipeline_timestral_123m_residual",
        ),
    }
    values = {}
    for row in origin_scores:
        if row["dataset"] != "m5_hierarchy" or row["split"] != "selection":
            continue
        mae = row["scores"].get("mae")
        if mae is None:
            continue
        values.setdefault((row["series_id"], row["provider"]), []).append(float(mae))
    result = []
    for series_id in sorted({key[0] for key in values}):
        row = {"series_id": series_id}
        for model, (before_name, after_name) in models.items():
            before_values = values.get((series_id, before_name), ())
            after_values = values.get((series_id, after_name), ())
            before = sum(before_values) / len(before_values) if before_values else None
            after = sum(after_values) / len(after_values) if after_values else None
            row[f"{model}_ensemble_mae"] = before
            row[f"{model}_corrected_mae"] = after
            row[f"{model}_mae_ratio"] = (
                after / before
                if before is not None and after is not None and before > 0
                else None
            )
            row[f"{model}_selection_origins"] = len(after_values)
        result.append(row)
    return result


def _objectives(summary, comparisons):
    rows = _serial_summary(summary)
    by_group = {(row["domain"], row["horizon"], row["provider"]): row for row in rows}
    significant = []
    domains = sorted({row["domain"] for row in rows})
    for domain in domains:
        candidate = next(
            (
                row
                for row in comparisons
                if row["domain"] == domain
                and row["provider"] == "pipeline_timestral_28m_calibrated"
                and row["comparator"] == "timestral_28m"
            ),
            None,
        )
        if (
            candidate
            and candidate["bootstrap"].get("lower", 0) > 0
            and candidate.get("holm_adjusted_p", 1) < 0.05
        ):
            significant.append(domain)

    m5_comparison = next(
        (
            row
            for row in comparisons
            if row["domain"] == "retail"
            and row["provider"] == "pipeline_timestral_28m_calibrated"
            and row["comparator"] == "seasonal_naive"
        ),
        None,
    )
    m5_skill_lower = (
        m5_comparison["bootstrap"].get("relative_skill_lower")
        if m5_comparison
        else None
    )
    calibration = {}
    for domain, horizon, provider in sorted(by_group):
        if provider not in {
            "pipeline_timestral_28m_calibrated",
            "pipeline_timestral_123m_calibrated",
        }:
            continue
        pipeline = by_group[(domain, horizon, provider)]
        reference = by_group.get((domain, horizon, "timestral_28m"), {})
        coverage = {
            level: pipeline.get(f"coverage_{level}") for level in ("0.5", "0.8", "0.9")
        }
        member = (
            "timestral_28m"
            if provider == "pipeline_timestral_28m_calibrated"
            else "timestral_123m"
        )
        reference = by_group.get((domain, horizon, member), {})
        calibration[f"{domain}:{horizon}:{provider}"] = {
            "reference_member": member,
            "coverage": coverage,
            "coverage_within_3pp": all(
                value is not None and abs(value - float(level)) <= 0.03
                for level, value in coverage.items()
            ),
            "crps": pipeline.get("crps"),
            "member_crps": reference.get("crps"),
            "crps_not_worse_than_member": (
                pipeline.get("crps") is not None
                and reference.get("crps") is not None
                and pipeline["crps"] <= reference["crps"]
            ),
        }
    calibration_passed = bool(calibration) and all(
        row["coverage_within_3pp"] and row["crps_not_worse_than_member"]
        for row in calibration.values()
    )
    auto_mase = {}
    auto_crps = {}
    calibrated_crps = {}
    groups = sorted({(row["domain"], row["horizon"]) for row in rows})
    for domain, horizon in groups:
        auto = by_group.get((domain, horizon, "pipeline_auto"), {})
        timestral = by_group.get((domain, horizon, "timestral_28m"), {})
        auto_mase_value, member_mase = auto.get("mase"), timestral.get("mase")
        if auto_mase_value is not None and member_mase is not None and member_mase > 0:
            auto_mase[f"{domain}:{horizon}"] = auto_mase_value / member_mase
        auto_crps_value, member_crps = auto.get("crps"), timestral.get("crps")
        if auto_crps_value is not None and member_crps is not None and member_crps > 0:
            auto_crps[f"{domain}:{horizon}"] = auto_crps_value / member_crps
        for provider, member in (
            ("pipeline_timestral_28m_calibrated", "timestral_28m"),
            ("pipeline_timestral_123m_calibrated", "timestral_123m"),
        ):
            candidate = by_group.get((domain, horizon, provider), {}).get("crps")
            reference = by_group.get((domain, horizon, member), {}).get("crps")
            if candidate is not None and reference is not None and reference > 0:
                calibrated_crps[f"{domain}:{horizon}:{provider}"] = (
                    candidate / reference
                )
    return {
        "pipeline_beats_timestral_28m_significantly_in_most_domains": {
            "passed": len(significant) > len(domains) / 2,
            "significant_domains": significant,
            "domain_count": len(domains),
        },
        "m5_skill_lower_bound_above_zero": {
            "passed": m5_skill_lower is not None and m5_skill_lower > 0,
            "relative_skill_lower": m5_skill_lower,
        },
        "coverage_and_crps": {
            "passed_for_every_domain_horizon": calibration_passed,
            "domains_and_horizons": calibration,
        },
        "pipeline_auto_mase_ratio_at_most_1_01": {
            "passed": bool(auto_mase)
            and all(value <= 1.01 for value in auto_mase.values()),
            "groups": auto_mase,
            "group_count": len(auto_mase),
        },
        "pipeline_auto_crps_ratio_at_most_1_05": {
            "passed": bool(auto_crps)
            and all(value <= 1.05 for value in auto_crps.values()),
            "groups": auto_crps,
            "group_count": len(auto_crps),
        },
        "calibrated_crps_ratio_at_most_1_05": {
            "passed": bool(calibrated_crps)
            and all(value <= 1.05 for value in calibrated_crps.values()),
            "groups": calibrated_crps,
            "group_count": len(calibrated_crps),
        },
    }


def _run_one(args, output):
    if args.reuse_artifacts is None:
        replay = run_forecast_replay(
            args.manifest,
            args.prepared,
            args.source_directory,
            args.split_file,
            output,
            replicate=args.replicate,
        )
        artifacts = _read_artifacts(output / "forecast_artifacts.jsonl")
    else:
        replay, artifacts = _load_reusable_artifacts(args)
    ablation = build_ablation(artifacts)
    projection = stable_projection(ablation)
    projection_path = output / "stability_projection.json"
    write_json(projection_path, projection)
    _write_jsonl(output / "origin_scores.jsonl", ablation["origin_scores"])
    _write_jsonl(output / "pipeline_forecasts.jsonl", ablation["pipeline_forecasts"])
    _ablation_table(output / "ablation.csv", ablation["summary"])
    m5_series_mae = _m5_residual_series_mae(ablation["origin_scores"])
    write_json(output / "m5_residual_series_mae.json", m5_series_mae)
    report = {
        "schema_version": 1,
        "status": "evaluated",
        "manifest_sha256": replay["manifest_sha256"],
        "split_sha256": replay["split_sha256"],
        "replicate": args.replicate,
        "partitions_scored": ["exploration", "selection"],
        "holdout_forecasts": 0,
        "holdout_score_rows": 0,
        "unavailable_optional": replay["unavailable_optional"],
        "metrics": _serial_summary(ablation["summary"]),
        "comparisons": ablation["comparisons"],
        "residual_tuning": ablation["residual_tuning"],
        "calibration_tuning": ablation["calibration_tuning"],
        "auto_selection": ablation["auto_selection"],
        "selection_origin_counts": ablation["origin_counts"],
        "m5_residual_series_mae": m5_series_mae,
        "objectives": _objectives(ablation["summary"], ablation["comparisons"]),
        "phase4": phase4_report(
            ablation["origin_scores"],
            ablation["summary"],
            ablation["comparisons"],
            ablation["auto_selection"],
            artifacts,
        ),
        "phase5": phase5_report(
            ablation["origin_scores"],
            ablation["summary"],
            ablation["auto_selection"],
            artifacts,
        ),
        "phase6": phase6_report(
            ablation["origin_scores"],
            ablation["summary"],
            ablation["auto_selection"],
            artifacts,
        ),
        "artifact_sha256": replay["artifact_sha256"],
        "projection_sha256": hashlib.sha256(projection_path.read_bytes()).hexdigest(),
    }
    write_json(output / "report.json", report)
    return report


def _child_command(args, replicate, output):
    command = [
        sys.executable,
        "-m",
        "benchmarks.pipeline_ablation",
        "--manifest",
        str(args.manifest.resolve()),
        "--prepared",
        str(args.prepared.resolve()),
        "--source-directory",
        str(args.source_directory.resolve()),
        "--split-file",
        str(args.split_file.resolve()),
        "--output",
        str(output.resolve()),
        "--replicate",
        str(replicate),
    ]
    if replicate == 1 and args.reuse_first_artifacts is not None:
        command.extend(["--reuse-artifacts", str(args.reuse_first_artifacts.resolve())])
    return command


def _parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--manifest", type=Path, default=Path("benchmarks/phase1b-manifest.yaml")
    )
    parser.add_argument("--prepared", type=Path, default=Path(".local/phase1b/data"))
    parser.add_argument("--source-directory", type=Path, default=Path(".local/data"))
    parser.add_argument(
        "--split-file", type=Path, default=Path("benchmarks/splits/phase1b.json")
    )
    parser.add_argument("--output", type=Path, default=Path(".local/phase1b"))
    parser.add_argument("--replicate", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--reuse-first-artifacts", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--reuse-artifacts", type=Path, help=argparse.SUPPRESS)
    return parser


def main():
    args = _parser().parse_args()
    if args.replicate is not None:
        try:
            _run_one(args, args.output)
        except DomainError as error:
            print(
                json.dumps({"code": error.code, "details": error.details}),
                file=sys.stderr,
            )
            raise SystemExit(2) from error
        return

    reports = []
    args.output.mkdir(parents=True, exist_ok=True)
    for replicate in (1, 2):
        output = args.output / f"run-{replicate:02d}"
        command = _child_command(args, replicate, output)
        completed = subprocess.run(command, check=False)
        if completed.returncode:
            raise SystemExit(completed.returncode)
        reports.append(json.loads((output / "report.json").read_text()))
    stable = reports[0]["projection_sha256"] == reports[1]["projection_sha256"]
    result = {
        "schema_version": 1,
        "stable": stable,
        "repetitions": [
            {
                "replicate": report["replicate"],
                "projection_sha256": report["projection_sha256"],
                "artifact_sha256": report["artifact_sha256"],
            }
            for report in reports
        ],
        "objectives": reports[0]["objectives"],
    }
    write_json(args.output / "stability.json", result)
    print(json.dumps(result, sort_keys=True))
    if not stable:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
