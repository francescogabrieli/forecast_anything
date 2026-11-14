"""Matched-origin Phase 1 ensemble ablation over Phase 0 forecast artifacts."""

from __future__ import annotations

import csv
import hashlib
import json
from bisect import bisect_left, bisect_right
from datetime import UTC, datetime
from pathlib import Path
from statistics import fmean

from forecast_anything.contracts import ForecastResult
from forecast_anything.evaluation.metrics import forecast_metrics
from forecast_anything.providers.ensemble import (
    DEFAULT_MAX_TRAINING_ORIGINS,
    STRATEGIES,
    combine_forecasts,
)

from .prepare import digest, load_manifest, write_json
from .scoring import bootstrap_skill_interval, diebold_mariano, score_origin

BASE_MODELS = ("baseline", "ets", "theta", "autoarima")
VARIANTS = tuple(f"ensemble_{strategy}" for strategy in STRATEGIES)
PARTITIONS = ("exploration", "selection")
MAX_CALIBRATION_ROWS = DEFAULT_MAX_TRAINING_ORIGINS
TABLE_FIELDS = (
    "dataset",
    "domain",
    "provider",
    "model_kind",
    "validation_origin_count",
    "mae",
    "mase",
    "smape",
    "relative_mae_to_baseline",
    "best_single_model",
    "best_single_mae",
    "mae_difference_vs_best_single",
    "dm_statistic",
    "dm_p_value",
    "dm_holm_adjusted_p",
    "bootstrap_skill_lower",
    "bootstrap_skill_upper",
    "significant_win",
)
SCORE_FIELDS = (
    "dataset",
    "provider",
    "split",
    "origin",
    "mae",
    "mase",
    "mase_reason",
    "smape",
    "smape_reason",
    "wql",
    "wql_reason",
)


def prior_calibration_rows(rows, origin, *, limit=MAX_CALIBRATION_ROWS):
    """Select only earlier development windows whose target labels have matured."""
    cutoff = origin.astimezone(UTC) if origin.tzinfo else None
    if cutoff is None or type(limit) is not int or limit < 1:
        raise ValueError("an aware origin and positive calibration limit are required")
    eligible = []
    for row in rows:
        if row.get("split") != "exploration":
            continue
        try:
            row_origin = datetime.fromisoformat(row["origin"]).astimezone(UTC)
            target_end = datetime.fromisoformat(row["target_end"]).astimezone(UTC)
        except (KeyError, TypeError, ValueError):
            continue
        if row_origin < cutoff and target_end <= cutoff:
            eligible.append((row_origin, row))
    eligible.sort(key=lambda item: item[0])
    return [row for _, row in eligible[-limit:]]


def _prior_prefix(rows, origin, origins, target_ends, limit):
    """Fast expanding calibration window for a frozen, chronological calendar."""
    before_origin = bisect_left(origins, origin)
    matured = bisect_right(target_ends, origin)
    end = min(before_origin, matured)
    return rows[max(0, end - limit) : end]


def _read_jsonl(path):
    rows = []
    with path.open() as stream:
        for line in stream:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _holdout_audit(source_run):
    report = json.loads((source_run / "report.json").read_text())
    if "final" in report.get("score_splits", ()):
        raise ValueError("Phase 0 source run scored the reserved holdout")
    score_rows = _read_csv(source_run / "origin_scores.csv")
    if any(row.get("split") == "final" for row in score_rows):
        raise ValueError("Phase 0 source run has holdout score rows")
    forecasts = _read_jsonl(source_run / "forecasts.jsonl")
    if any(row.get("split") == "final" for row in forecasts):
        raise ValueError("Phase 0 source run has holdout forecasts")
    for path in source_run.glob("residuals.*.jsonl"):
        rows = _read_jsonl(path)
        if any(row.get("split") == "final" for row in rows):
            raise ValueError("Phase 0 source run has holdout residuals")

    reserved_origins = 0
    for row in _read_csv(source_run / "origins.csv"):
        if row.get("split") == "final":
            if row.get("status") != "reserved":
                raise ValueError("Phase 0 source run materialized a holdout origin")
            reserved_origins += 1
    for dataset in report.get("datasets", {}).values():
        for provider in dataset.get("providers", {}).values():
            final = provider.get("splits", {}).get("final", {})
            if (
                final.get("status") != "reserved"
                or final.get("origin_count") != 0
                or final.get("count") != 0
                or any(
                    final.get(key) not in (None, "", {})
                    for key in (
                        "mae",
                        "mase",
                        "smape",
                        "wql",
                        "pinball",
                        "intervals",
                        "relative_mae",
                        "bootstrap_skill",
                        "diebold_mariano",
                    )
                )
            ):
                raise ValueError("Phase 0 report contains holdout metrics")
    return {
        "status": "reserved_unscored",
        "reserved_origin_rows": reserved_origins,
        "forecast_rows": 0,
        "score_rows": 0,
        "residual_rows": 0,
    }


def _read_csv(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def _write_csv(path, fields, rows):
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def _origin_groups(rows):
    grouped = {}
    for row in rows:
        if row.get("split") not in PARTITIONS:
            continue
        key = (row["dataset"], row["split"], row["origin"])
        if row["provider"] in grouped.setdefault(key, {}):
            raise ValueError("duplicate provider forecast for one origin")
        grouped[key][row["provider"]] = row
    return grouped


def _common_cohorts(grouped, dataset_names):
    cohorts = {}
    for dataset in dataset_names:
        for partition in PARTITIONS:
            cohorts[(dataset, partition)] = [
                {
                    "dataset": dataset,
                    "split": partition,
                    "origin": origin,
                    "target_end": max(
                        datetime.fromisoformat(value).astimezone(UTC)
                        for value in rows["baseline"]["target_times"]
                    ).isoformat(),
                    "models": rows,
                }
                for (name, split, origin), rows in sorted(grouped.items())
                if name == dataset
                and split == partition
                and set(BASE_MODELS) <= rows.keys()
            ]
    return cohorts


def _training_example(row):
    models = row["models"]
    baseline = models["baseline"]
    return {
        "origin": row["origin"],
        "series_ids": baseline["series_ids"],
        "predictions": {
            provider: models[provider]["forecast"]["point"] for provider in BASE_MODELS
        },
        "actual": baseline["actual"],
    }


def _score(forecast, actual, history, period):
    actual_matrix = tuple(tuple(float(value) for value in row) for row in actual)
    history_matrix = tuple(tuple(float(value) for value in row) for row in history)
    core = forecast_metrics(forecast, actual_matrix)
    metrics = score_origin(
        forecast,
        actual=actual_matrix,
        history=history_matrix,
        period=period,
        core_metrics=core,
    )
    return {"mae": core["mae"], **metrics}


def _holm_adjust(p_values):
    ordered = sorted(
        ((index, value) for index, value in enumerate(p_values) if value is not None),
        key=lambda pair: (pair[1], pair[0]),
    )
    adjusted = [None] * len(p_values)
    running = 0.0
    count = len(ordered)
    for rank, (index, value) in enumerate(ordered):
        running = max(running, min(1.0, (count - rank) * value))
        adjusted[index] = running
    return adjusted


def _canonical_hash(value):
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def evaluate_ablation(source_run, manifest, split_file, output):
    """Score singles and four variants on identical development/validation origins."""
    source_run, manifest, split_file, output = map(
        Path, (source_run, manifest, split_file, output)
    )
    holdout = _holdout_audit(source_run)
    source_report = json.loads((source_run / "report.json").read_text())
    frozen = json.loads((source_run / "frozen_calendar.json").read_text())
    split = json.loads(split_file.read_text())
    if source_report["frozen_splits"]["split_sha256"] != split["split_sha256"]:
        raise ValueError("source run does not use the requested frozen Phase 0 split")
    if "final" in source_report.get("score_splits", ()):
        raise ValueError("final holdout must remain unscored")
    specification = load_manifest(manifest)
    rows = _read_jsonl(source_run / "forecasts.jsonl")
    grouped = _origin_groups(rows)
    cohorts = _common_cohorts(grouped, tuple(specification["datasets"]))
    if not any(cohorts.values()):
        raise ValueError("no origins are shared by all Phase 0 statistical models")

    origin_scores = []
    for (dataset, partition), cohort in cohorts.items():
        if not cohort:
            continue
        period = specification["datasets"][dataset]["period"]
        development = cohorts[(dataset, "exploration")]
        development.sort(key=lambda row: row["origin"])
        development_origins = [
            datetime.fromisoformat(row["origin"]).astimezone(UTC) for row in development
        ]
        development_target_ends = [
            datetime.fromisoformat(row["target_end"]).astimezone(UTC)
            for row in development
        ]
        if development_target_ends != sorted(development_target_ends):
            raise ValueError("frozen development targets are not chronological")
        for current in cohort:
            current_origin = datetime.fromisoformat(current["origin"]).astimezone(UTC)
            training_origins = _prior_prefix(
                development,
                current_origin,
                development_origins,
                development_target_ends,
                MAX_CALIBRATION_ROWS,
            )
            training = [_training_example(item) for item in training_origins]
            baseline = current["models"]["baseline"]
            actual = baseline["actual"]
            history = baseline["history"]
            current_forecasts = {
                provider: ForecastResult.model_validate(
                    current["models"][provider]["forecast"]
                )
                for provider in BASE_MODELS
            }
            for provider, forecast in current_forecasts.items():
                score = _score(forecast, actual, history, period)
                origin_scores.append(
                    {
                        "dataset": dataset,
                        "provider": provider,
                        "split": partition,
                        "origin": current["origin"],
                        **score,
                    }
                )
            for strategy in STRATEGIES:
                variant = f"ensemble_{strategy}"
                forecast = combine_forecasts(
                    current_forecasts,
                    strategy=strategy,
                    training_examples=training,
                    provider_id=variant,
                )
                score = _score(forecast, actual, history, period)
                origin_scores.append(
                    {
                        "dataset": dataset,
                        "provider": variant,
                        "split": partition,
                        "origin": current["origin"],
                        **score,
                    }
                )

    validation_report = {}
    comparisons = []
    for dataset in specification["datasets"]:
        scores = {
            provider: [
                row
                for row in origin_scores
                if row["dataset"] == dataset
                and row["split"] == "selection"
                and row["provider"] == provider
            ]
            for provider in (*BASE_MODELS, *VARIANTS)
        }
        cohort_sizes = {len(values) for values in scores.values() if values}
        if (
            any(not scores[name] for name in (*BASE_MODELS, *VARIANTS))
            or len(cohort_sizes) != 1
        ):
            validation_report[dataset] = {"status": "insufficient_common_origins"}
            continue
        means = {
            name: fmean(row["mae"] for row in values) for name, values in scores.items()
        }
        best_single = min(BASE_MODELS, key=lambda name: (means[name], name))
        baseline_mae = means["baseline"]
        config = frozen[dataset]
        validation_report[dataset] = {
            "status": "evaluated",
            "origin_count": len(scores["baseline"]),
            "best_single_model": best_single,
            "best_single_mae": means[best_single],
            "providers": {},
        }
        comparisons_by_provider = {}
        for provider in VARIANTS:
            losses = [row["mae"] for row in scores[provider]]
            for comparator in BASE_MODELS:
                comparator_losses = [row["mae"] for row in scores[comparator]]
                dm = diebold_mariano(
                    losses,
                    comparator_losses,
                    horizon=config["horizon"],
                    stride=config["stride"],
                )
                comparison_item = {
                    "dataset": dataset,
                    "provider": provider,
                    "comparator": comparator,
                    "mae": means[provider],
                    "comparator_mae": means[comparator],
                    "mae_difference": means[provider] - means[comparator],
                    "diebold_mariano": dm,
                }
                if comparator == best_single:
                    seed = int(
                        hashlib.sha256(
                            f"{split['split_sha256']}:{dataset}:{provider}:validation".encode()
                        ).hexdigest()[:16],
                        16,
                    )
                    comparison_item["bootstrap_skill"] = bootstrap_skill_interval(
                        losses,
                        comparator_losses,
                        horizon=config["horizon"],
                        stride=config["stride"],
                        seed=seed,
                    )
                    comparisons_by_provider[provider] = comparison_item
                comparisons.append(comparison_item)
        for provider in (*BASE_MODELS, *VARIANTS):
            comparison_item = comparisons_by_provider.get(provider)
            validation_report[dataset]["providers"][provider] = {
                "mae": means[provider],
                "mase": fmean(
                    row["mase"] for row in scores[provider] if row["mase"] is not None
                )
                if any(row["mase"] is not None for row in scores[provider])
                else None,
                "smape": fmean(
                    row["smape"] for row in scores[provider] if row["smape"] is not None
                )
                if any(row["smape"] is not None for row in scores[provider])
                else None,
                "relative_mae_to_baseline": means[provider] / baseline_mae
                if baseline_mae
                else None,
                "diebold_mariano": comparison_item["diebold_mariano"]
                if comparison_item
                else None,
                "bootstrap_skill": comparison_item.get("bootstrap_skill")
                if comparison_item
                else None,
            }
    adjusted = _holm_adjust(
        [item["diebold_mariano"].get("p_value") for item in comparisons]
    )
    for item, adjusted_p in zip(comparisons, adjusted, strict=True):
        item["holm_adjusted_p"] = adjusted_p
        validation_report[item["dataset"]].setdefault(
            "pairwise_diebold_mariano", {}
        ).setdefault(item["provider"], {})[item["comparator"]] = {
            **item["diebold_mariano"],
            "holm_adjusted_p": adjusted_p,
        }
    table_rows = []
    significant_wins = []
    for dataset, result in validation_report.items():
        if result.get("status") != "evaluated":
            continue
        best_single = result["best_single_model"]
        best_mae = result["best_single_mae"]
        for provider in (*BASE_MODELS, *VARIANTS):
            values = result["providers"][provider]
            comparison = next(
                (
                    item
                    for item in comparisons
                    if item["dataset"] == dataset
                    and item["provider"] == provider
                    and item.get("comparator") == best_single
                ),
                None,
            )
            adjusted_p = comparison.get("holm_adjusted_p") if comparison else None
            dm = values["diebold_mariano"] or {}
            bootstrap = values["bootstrap_skill"] or {}
            win = bool(
                provider in VARIANTS
                and values["mae"] < best_mae
                and adjusted_p is not None
                and adjusted_p < 0.05
            )
            if win:
                significant_wins.append({"dataset": dataset, "provider": provider})
            table_rows.append(
                {
                    "dataset": dataset,
                    "domain": source_report["datasets"][dataset]["domain"],
                    "provider": provider,
                    "model_kind": "ensemble" if provider in VARIANTS else "single",
                    "validation_origin_count": result["origin_count"],
                    "mae": values["mae"],
                    "mase": values["mase"],
                    "smape": values["smape"],
                    "relative_mae_to_baseline": values["relative_mae_to_baseline"],
                    "best_single_model": best_single if provider in VARIANTS else "",
                    "best_single_mae": best_mae if provider in VARIANTS else "",
                    "mae_difference_vs_best_single": comparison["mae_difference"]
                    if comparison
                    else "",
                    "dm_statistic": dm.get("statistic"),
                    "dm_p_value": dm.get("p_value"),
                    "dm_holm_adjusted_p": adjusted_p,
                    "bootstrap_skill_lower": bootstrap.get("lower"),
                    "bootstrap_skill_upper": bootstrap.get("upper"),
                    "significant_win": win,
                }
            )

    output.mkdir(parents=True, exist_ok=True)
    table_rows.sort(
        key=lambda row: (row["dataset"], row["model_kind"], row["provider"])
    )
    origin_scores.sort(
        key=lambda row: (row["dataset"], row["split"], row["origin"], row["provider"])
    )
    _write_csv(output / "ablation.csv", TABLE_FIELDS, table_rows)
    _write_csv(output / "origin_scores.csv", SCORE_FIELDS, origin_scores)
    projection = [{key: row[key] for key in SCORE_FIELDS} for row in origin_scores]
    report = {
        "schema_version": 1,
        "status": "evaluated",
        "criterion": {
            "description": "At least one ensemble must beat the best single model on validation with overlap-corrected DM p<0.05 after Holm correction across every dataset, ensemble variant, and single-model comparator.",
            "success": bool(significant_wins),
            "significant_wins": significant_wins,
            "comparison_count": len(comparisons),
        },
        "protocol": {
            "base_models": list(BASE_MODELS),
            "ensemble_variants": list(VARIANTS),
            "matched_origins": True,
            "calibration_origin_limit": MAX_CALIBRATION_ROWS,
            "development_training": "expanding prior development rows whose target_end is no later than the scored origin",
            "validation_training": "development rows only, whose target_end is no later than the scored origin",
            "bootstrap": "paired moving-block with frozen horizon and effective stride",
            "diebold_mariano": "Newey-West overlap correction using frozen horizon and effective stride",
            "multiple_comparison_correction": "Holm across all validation dataset/ensemble-variant/single-model DM tests",
            "split_sha256": split["split_sha256"],
        },
        "code_sha256": {
            "ensemble_benchmark": digest(Path(__file__)),
            "ensemble_provider": digest(
                Path(__file__).resolve().parents[1]
                / "src/forecast_anything/providers/ensemble.py"
            ),
        },
        "holdout": holdout,
        "validation": validation_report,
        "score_projection_sha256": _canonical_hash(projection),
        "files": {"ablation": "ablation.csv", "origin_scores": "origin_scores.csv"},
    }
    write_json(output / "report.json", report)
    return report
