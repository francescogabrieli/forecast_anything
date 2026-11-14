"""Evaluate Phase 2 on frozen M5 development and validation origins."""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from statistics import fmean

from forecast_anything.contracts import ForecastResult
from forecast_anything.evaluation.residual_correction import (
    Residual,
    TrainingWindow,
    fit_ridge,
    residual_features,
)

from .ensemble import _holdout_audit, _read_jsonl, _score, _write_csv
from .frozen_splits import _hash_json
from .m5_covariates import (
    DAY,
    calendar_features,
    completed_weeks,
    external_features,
    known_sales_features,
    price_features,
    read_calendar,
    read_item_stores,
    read_price_history,
)
from .prepare import _m5_source_files, digest, load_manifest, write_json
from .scoring import bootstrap_skill_interval, diebold_mariano

DATASET = "m5_retail"
PARTITIONS = ("exploration", "selection")
COMPARATORS = ("baseline", "timestral")
FULL = "ridge_calendar_external"
VARIANTS = {
    "ridge_history": (False, False),
    "ridge_calendar": (True, False),
    "ridge_external": (False, True),
    FULL: (True, True),
}
ALPHAS = (0.001, 0.01, 0.1, 1.0, 10.0)
FOLD_SIZE = 56
FOLD_COUNT = 3


def _index(rows, *, provider=None):
    indexed = {}
    for row in rows:
        if row["dataset"] != DATASET or (
            provider is not None and row["provider"] != provider
        ):
            continue
        key = row["split"], row["origin"]
        if key[0] not in PARTITIONS or key in indexed:
            raise ValueError("duplicate or unscorable M5 artifact row")
        indexed[key] = row
    return indexed


def _source_origins(source, manifest, split_path):
    report = json.loads((source / "report.json").read_text())
    split = json.loads(split_path.read_text())
    if (
        report["frozen_splits"]["split_sha256"] != split["split_sha256"]
        or report["manifest_sha256"] != digest(manifest)
        or split["manifest_sha256"] != digest(manifest)
    ):
        raise ValueError(
            "source run does not match the requested Phase 0 manifest and split"
        )
    frozen = split["datasets"][DATASET]
    calendar = json.loads((source / "frozen_calendar.json").read_text())[DATASET]
    for partition in (*PARTITIONS, "final"):
        origins = calendar["origins"][partition]
        if (
            len(origins) != frozen["origin_count"][partition]
            or _hash_json(origins) != frozen["origin_sha256"][partition]
        ):
            raise ValueError(f"source run differs from frozen origins for {partition}")
    return frozen, calendar


def _records(source, frozen, calendar, config, manifest):
    forecasts = _read_jsonl(source / "forecasts.jsonl")
    baseline, model = (_index(forecasts, provider=name) for name in COMPARATORS)
    panels = _index(
        _read_jsonl(source / "residuals.timestral.jsonl"), provider="timestral"
    )
    expected = {}
    for partition in PARTITIONS:
        for value in calendar["origins"][partition]:
            expected[partition, value] = datetime.fromisoformat(value)
    validation = {key for key in expected if key[0] == "selection"}
    if (
        not validation
        or not validation <= model.keys()
        or model.keys() != baseline.keys()
        or panels.keys() != model.keys()
        or not model.keys() <= expected.keys()
    ):
        raise ValueError(
            "require paired Phase 0 origins and complete frozen validation"
        )
    pins = json.loads(
        (Path(__file__).parent.parent / "integrations/models.lock.json").read_text()
    )["timestral"]
    revision = (
        f"{pins['weights']['repo']}@{pins['weights']['revision']};"
        f"code={pins['code']['revision']}"
    )
    horizon = frozen["horizon"]
    for key in sorted(model):
        origin = expected[key]
        base, timestral, panel = baseline[key], model[key], panels[key]
        names = [config["series_id"]]
        units = [config["unit"]]
        actual = timestral["actual"]
        target_dates = tuple(origin + (lead + 1) * DAY for lead in range(horizon))
        target_times = [date.isoformat() for date in target_dates]
        base_result, model_result = (
            ForecastResult.model_validate(row["forecast"]) for row in (base, timestral)
        )
        if (
            any(
                row["series_ids"] != names
                or row["units"] != units
                or row["target_times"] != target_times
                or row["actual"] != actual
                or list(result.series_ids) != names
                or list(result.units) != units
                or result.timestamps != target_dates
                or result.point is None
                for row, result in ((base, base_result), (timestral, model_result))
            )
            or len(base["history"]) != 1
            or len(base["history"][0]) != config["context"]
            or base_result.provider_id != "seasonal_naive"
            or model_result.provider_id != "timestral"
            or model_result.provider_revision != revision
            or panel["provider_id"] != "timestral"
            or panel["provider_revision"] != revision
            or panel["manifest_sha256"] != digest(manifest)
            or panel["series_ids"] != names
            or panel["target_timestamps"] != target_times
            or panel["horizon"] != horizon
            or panel["assumed_available_at"] != config["assumed_available_at"]
            or len(actual) != 1
        ):
            raise ValueError(
                "Phase 0 forecasts, targets or residual panel do not align"
            )
        errors = tuple(
            observed - point
            for observed, point in zip(actual[0], model_result.point[0], strict=True)
        )
        if panel["errors"] != [list(errors)]:
            raise ValueError(
                "archived residual panel does not match Phase 0 point errors"
            )
        availability = datetime.fromisoformat(panel["available_at"])
        residual = Residual(
            names[0], origin, target_dates[-1], availability, errors[-1]
        )
        yield (
            key[0],
            base_result,
            model_result,
            actual,
            base["history"],
            errors,
            residual,
        )


def _windows(records, calendar, prices):
    residuals = [record[-1] for record in records]
    windows = {name: [] for name in VARIANTS}
    for split, _, model, _, history, errors, residual in records:
        origin = residual.origin
        history_features = (
            *known_sales_features(tuple(history[0])),
            *residual_features(
                residuals, series_id=residual.series_id, origin=origin, step=DAY
            ),
        )
        price = price_features(prices, origin)
        for name, (with_calendar, with_external) in VARIANTS.items():
            features = []
            for lead, target in enumerate(model.timestamps, 1):
                cells = [lead / len(model.timestamps), *history_features]
                if with_calendar:
                    cells.extend(calendar_features(calendar, origin, target))
                if with_external:
                    cells.extend(external_features(calendar, price, origin, target))
                features.append(tuple(cells))
            windows[name].append(
                TrainingWindow(
                    split, origin, residual.available_at, tuple(features), errors
                )
            )
    return windows


def _choose_alpha(development):
    start = len(development) - FOLD_COUNT * FOLD_SIZE
    if start < FOLD_SIZE:
        raise ValueError(
            "insufficient development windows for chronological ridge tuning"
        )
    losses = {alpha: [] for alpha in ALPHAS}
    for offset in range(start, len(development), FOLD_SIZE):
        assessment = development[offset : offset + FOLD_SIZE]
        for alpha in ALPHAS:
            estimator = fit_ridge(
                development[:offset], cutoff=assessment[0].origin, alpha=alpha
            )
            for row in assessment:
                losses[alpha].append(
                    fmean(
                        abs(error - correction)
                        for error, correction in zip(
                            row.errors, estimator.predict(row.features), strict=True
                        )
                    )
                )
    means = {alpha: fmean(values) for alpha, values in losses.items()}
    return min(means, key=means.__getitem__), means


def _fit_and_score(records, windows, period):
    scores = {name: [] for name in (*COMPARATORS, *VARIANTS)}
    validation = [record for record in records if record[0] == "selection"]
    cutoff = validation[0][-1].origin
    tuning = {}
    for provider, rows in windows.items():
        development = [row for row in rows if row.split == "exploration"]
        alpha, dev_mae = _choose_alpha(development)
        estimator = fit_ridge(development, cutoff=cutoff, alpha=alpha)
        test_rows = [row for row in rows if row.split == "selection"]
        tuning[provider] = {"alpha": alpha, "development_fold_mae": dev_mae}
        for row, (_, _, base, actual, history, _, _) in zip(
            test_rows, validation, strict=True
        ):
            points = tuple(
                float(point + correction)
                for point, correction in zip(
                    base.point[0], estimator.predict(row.features), strict=True
                )
            )
            result = base.model_copy(
                update={
                    "point": (points,),
                    "quantiles": None,
                    "paths": None,
                    "sample_group_id": None,
                    "provider_id": provider,
                    "provider_revision": "phase2-ridge-v1",
                    "assumptions": (
                        *base.assumptions,
                        "point-only residual correction",
                    ),
                }
            )
            scores[provider].append(_score(result, actual, history, period))
    for _, baseline, model, actual, history, _, _ in validation:
        scores["baseline"].append(_score(baseline, actual, history, period))
        scores["timestral"].append(_score(model, actual, history, period))
    return scores, tuning


def _comparison(scores, model, reference, frozen):
    observed = [row["mae"] for row in scores[model]]
    comparator = [row["mae"] for row in scores[reference]]
    settings = {"horizon": frozen["horizon"], "stride": frozen["stride"]}
    return {
        "mae_improvement": fmean(comparator) - fmean(observed),
        "relative_mae_skill": bootstrap_skill_interval(
            observed, comparator, **settings
        ),
        "diebold_mariano": diebold_mariano(observed, comparator, **settings),
    }


def evaluate_ablation(source, manifest, split_path, output):
    holdout = _holdout_audit(source)
    frozen, source_calendar = _source_origins(source, manifest, split_path)
    config = load_manifest(manifest)["datasets"][DATASET]
    records = list(_records(source, frozen, source_calendar, config, manifest))
    through = datetime.fromisoformat(frozen["selection_end"])
    local, source_hashes = _m5_source_files(manifest, config)
    calendar = read_calendar(local["calendar.csv"], through)
    if list(calendar) != [
        date
        for value in source_calendar["timestamps"]
        if (date := datetime.fromisoformat(value)) <= through
    ]:
        raise ValueError("M5 covariates differ from the frozen sales calendar")
    universe = read_item_stores(local["sales_train_validation.csv"])
    if len(universe) != config["expected_source_rows"]:
        raise ValueError(
            "M5 price universe must match the frozen aggregate item-store count"
        )
    prices = read_price_history(
        local["sell_prices.csv"], completed_weeks(calendar), universe
    )
    scores, tuning = _fit_and_score(
        records, _windows(records, calendar, prices), config["period"]
    )
    comparisons = {
        name: {
            reference: _comparison(scores, name, reference, frozen)
            for reference in COMPARATORS
        }
        for name in VARIANTS
    }
    increments = {
        "calendar_given_history": _comparison(
            scores, "ridge_calendar", "ridge_history", frozen
        ),
        "calendar_given_external": _comparison(scores, FULL, "ridge_external", frozen),
        "external_given_history": _comparison(
            scores, "ridge_external", "ridge_history", frozen
        ),
        "external_given_calendar": _comparison(scores, FULL, "ridge_calendar", frozen),
    }
    summary = {}
    for name, rows in scores.items():
        summary[name] = {
            "origins": len(rows),
            **{
                metric: fmean(row[metric] for row in rows)
                if all(row[metric] is not None for row in rows)
                else None
                for metric in ("mae", "mase", "smape", "wql")
            },
        }
    lower = comparisons[FULL]["baseline"]["relative_mae_skill"]["lower"]
    result = {
        "dataset": DATASET,
        "split_sha256": digest(split_path),
        "input_sha256": {
            **source_hashes,
            **{
                name: digest(source / name)
                for name in ("forecasts.jsonl", "residuals.timestral.jsonl")
            },
        },
        "base_provider_revision": records[0][2].provider_revision,
        "holdout": {**holdout, "unique_origins": frozen["origin_count"]["final"]},
        "scored_development_origins": sum(
            record[0] == "exploration" for record in records
        ),
        "frozen_development_origins": frozen["origin_count"]["exploration"],
        "tuning": tuning,
        "validation": summary,
        "comparisons": comparisons,
        "increments": increments,
        "plan_passed": lower is not None and lower > 0,
    }
    output.mkdir(parents=True, exist_ok=True)
    write_json(output / "report.json", result)
    table = []
    for name, row in summary.items():
        cells = {}
        for reference in COMPARATORS:
            comparison = comparisons.get(name, {}).get(reference, {})
            skill = comparison.get("relative_mae_skill", {})
            cells.update(
                {
                    f"mae_improvement_vs_{reference}": comparison.get(
                        "mae_improvement"
                    ),
                    **{
                        f"{key}_vs_{reference}": skill.get(key)
                        for key in ("estimate", "lower", "upper")
                    },
                }
            )
        table.append({"provider": name, **row, **cells})
    _write_csv(output / "ablation.csv", tuple(table[0]), table)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source-run", "manifest", "split-file", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    evaluate_ablation(args.source_run, args.manifest, args.split_file, args.output)
    print(args.output / "ablation.csv")


if __name__ == "__main__":
    main()
