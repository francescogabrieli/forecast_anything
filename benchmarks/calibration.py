"""Evaluate original, split-CQR and adaptive CQR on the frozen Phase 0 replay."""

from __future__ import annotations

import argparse
import gzip
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

from forecast_anything.evaluation.conformal import (
    LEVELS,
    AdaptiveCQR,
    cqr_offsets,
    fit_scores,
    quantile_crps,
)

from .calibration_source import PROVIDER, read_series, source_metadata
from .ensemble import _write_csv
from .prepare import digest, write_json

METHODS = ("original", "cqr", "adaptive")
TOLERANCE = 0.03
GAMMA = 0.01
MACRO_FALLBACK = {
    "m4_daily_d3": ("m4_daily_d1", "m4_daily_d2"),
}


def _replay(grid, pools, validation):
    fixed = [cqr_offsets(pool) for pool in pools]
    engines = [AdaptiveCQR(grid, pool, gamma=GAMMA) for pool in pools]
    original, cqr, adaptive = [], [], []
    for window in validation:
        original.append([cell.quantiles for cell in window])
        cqr.append(
            [
                grid.adjust(cell.quantiles, offset)
                for cell, offset in zip(window, fixed, strict=True)
            ]
        )
        issued = []
        for cell, engine in zip(window, engines, strict=True):
            forecast = engine.issue(cell.origin, cell.quantiles)
            engine.enqueue(cell, forecast)
            issued.append(forecast)
        adaptive.append(issued)
    return (
        dict(zip(METHODS, map(np.asarray, (original, cqr, adaptive)), strict=True)),
        [engine.update_count for engine in engines],
    )


def _series_stats(grid, forecasts, validation):
    actual = np.asarray([[cell.actual for cell in window] for window in validation])
    statistics = {}
    for method, quantiles in forecasts.items():
        low, high = quantiles[..., grid.low], quantiles[..., grid.high]
        observed = actual[..., None]
        errors = observed - quantiles
        probabilities = np.asarray(grid.levels)
        pinball = np.maximum(probabilities * errors, (probabilities - 1) * errors)
        statistics[method] = {
            "hits": ((low <= observed) & (observed <= high)).sum(axis=0),
            "width": (high - low).mean(axis=0),
            "crps": quantile_crps(grid.levels, quantiles, actual).mean(axis=0),
            "pinball": pinball.mean(axis=0),
        }
    return statistics


def _export_forecasts(output, dataset, grid, validation, forecasts):
    path = output / f"calibrated.{dataset}.jsonl.gz"
    # Write to a temporary sibling so retries cannot expose an incomplete series.
    temporary = path.with_suffix(".tmp")
    with (
        temporary.open("wb") as file,
        gzip.GzipFile(filename="", mode="wb", fileobj=file, mtime=0) as stream,
    ):
        for index, window in enumerate(validation):
            row = {
                "dataset": dataset,
                "split": "selection",
                "origin": window[0].origin.isoformat(),
                "targets": [cell.target.isoformat() for cell in window],
                "levels": grid.levels,
                "quantiles": {
                    method: forecasts[method][index].tolist() for method in METHODS[1:]
                },
            }
            stream.write((json.dumps(row, allow_nan=False) + "\n").encode())
    temporary.replace(path)


def _coverage_row(method, domain, dataset, lead, level, hits, count, width=None):
    coverage = hits / count
    return {
        "method": method,
        "domain": domain,
        "dataset": dataset,
        "lead": lead,
        "nominal": level,
        "empirical": coverage,
        "error_pp": 100 * (coverage - level),
        "n": count,
        "covered": hits,
        "mean_width": width,
        "within_3pp": abs(coverage - level) <= TOLERANCE + 1e-12,
    }


def _report_rows(dataset, config, statistics, count, grid):
    domain, unit = config["domain"], config["unit"]
    coverage, scores, pinball = [], [], []
    baseline = statistics["original"]["crps"]
    for method, values in statistics.items():
        means = values["crps"]
        for column in (*range(len(means)), None):
            lead = "all" if column is None else column + 1
            score = float(means.mean() if column is None else means[column])
            original = float(baseline.mean() if column is None else baseline[column])
            n = count * len(means) if column is None else count
            scores.append(
                {
                    "method": method,
                    "domain": domain,
                    "dataset": dataset,
                    "unit": unit,
                    "lead": lead,
                    "n": n,
                    "crps": score,
                    "original_crps": original,
                    "delta": score - original,
                    "delta_pct": 100 * (score / original - 1) if original else None,
                }
            )
            loss = (
                values["pinball"].mean(axis=0)
                if column is None
                else values["pinball"][column]
            )
            pinball.extend(
                {
                    "method": method,
                    "domain": domain,
                    "dataset": dataset,
                    "lead": lead,
                    "quantile": level,
                    "n": n,
                    "unit": unit,
                    "pinball": float(value),
                }
                for level, value in zip(grid.levels, loss, strict=True)
            )
            for index, level in enumerate(LEVELS):
                hits = values["hits"][:, index]
                width = values["width"][:, index]
                coverage.append(
                    _coverage_row(
                        method,
                        domain,
                        dataset,
                        lead,
                        level,
                        int(hits.sum() if column is None else hits[column]),
                        n,
                        float(width.mean() if column is None else width[column]),
                    )
                )
    return coverage, scores, pinball


def _domain_rows(rows):
    totals = defaultdict(lambda: [0, 0])
    for row in rows:
        keys = (row["method"], row["domain"], row["lead"], row["nominal"])
        total = totals[keys]
        total[0] += row["covered"]
        total[1] += row["n"]
    return [
        _coverage_row(method, domain, "", lead, level, hits, count)
        for (method, domain, lead, level), (hits, count) in totals.items()
    ]


def _eligible_development(windows):
    return [window for window in windows if window[0].split == "exploration"]


def _score_pools(grid, development, cutoff, horizon):
    return [
        fit_scores(grid, [window[lead] for window in development], cutoff)
        for lead in range(horizon)
    ]


def evaluate(source, manifest, split_file, output, *, export_quantiles=False):
    metadata = source_metadata(source, manifest, split_file)
    config, frozen, _, report = metadata
    coverage, crps, pinball = [], [], []
    details = {}
    output.mkdir(parents=True, exist_ok=True)
    donor_names = {name for names in MACRO_FALLBACK.values() for name in names}
    donors = {}
    for name, grid, windows in read_series(source, metadata):
        validation = [window for window in windows if window[0].split == "selection"]
        if not validation:
            raise ValueError(f"no quantile validation origins for {name}")
        cutoff = validation[0][0].origin
        development = _eligible_development(windows)
        horizon = frozen["datasets"][name]["horizon"]
        if name in donor_names:
            donors[name] = development
        pools = _score_pools(grid, development, cutoff, horizon)
        fallback = []
        # At 90% the finite split-CQR order statistic requires at least nine cells.
        if min(pool.shape[1] for pool in pools) < 9:
            fallback = list(MACRO_FALLBACK.get(name, ()))
            if not fallback or any(donor not in donors for donor in fallback):
                raise ValueError(f"insufficient eligible calibration cells for {name}")
            for donor in fallback:
                borrowed = _score_pools(grid, donors[donor], cutoff, horizon)
                pools = [
                    np.sort(np.concatenate((left, right), axis=1), axis=1)
                    for left, right in zip(pools, borrowed, strict=True)
                ]
        forecasts, updates = _replay(grid, pools, validation)
        statistics = _series_stats(grid, forecasts, validation)
        if export_quantiles:
            _export_forecasts(output, name, grid, validation, forecasts)
        for destination, group in zip(
            (coverage, crps, pinball),
            _report_rows(name, config[name], statistics, len(validation), grid),
            strict=True,
        ):
            destination.extend(group)
        details[name] = {
            "development_origins": len(development),
            "validation_origins": len(validation),
            "frozen_validation_origins": frozen["datasets"][name]["origin_count"][
                "selection"
            ],
            "validation_origins_excluded": (
                frozen["datasets"][name]["origin_count"]["selection"] - len(validation)
            ),
            "first_validation_origin": cutoff.isoformat(),
            "development_calibration_count_by_lead": [pool.shape[1] for pool in pools],
            "adaptive_updates_by_lead": updates,
            "borrowed_development_series": fallback,
            "provider_revision": report["datasets"][name]["providers"][PROVIDER][
                "provider_revision"
            ],
        }

    domains = _domain_rows(coverage)
    for filename, rows in (
        ("coverage_by_series.csv", coverage),
        ("coverage_by_domain.csv", domains),
        ("crps.csv", crps),
        ("pinball.csv", pinball),
    ):
        _write_csv(output / filename, tuple(rows[0]), rows)
    overall = [row for row in domains if row["lead"] == "all"]
    domain_names = sorted({row["domain"] for row in overall})
    result = {
        "provider": PROVIDER,
        "manifest_sha256": digest(manifest),
        "split_sha256": frozen["split_sha256"],
        "input_sha256": {
            name: digest(source / name)
            for name in (
                "report.json",
                "frozen_calendar.json",
                f"residuals.{PROVIDER}.jsonl",
                "ledger.sqlite",
            )
        },
        "series": details,
        "coverage": overall,
        "coverage_tolerance_pp": 100 * TOLERANCE,
        "adaptive_gamma": GAMMA,
        "criterion_by_domain": {
            method: {
                domain: all(
                    row["within_3pp"]
                    for row in overall
                    if row["domain"] == domain and row["method"] == method
                )
                for domain in domain_names
            }
            for method in METHODS
        },
        "all_domains_pass": {
            method: all(row["within_3pp"] for row in overall if row["method"] == method)
            for method in METHODS
        },
        "worst_lead_error_pp": {
            method: max(
                abs(row["error_pp"])
                for row in domains
                if row["method"] == method and row["lead"] != "all"
            )
            for method in METHODS
        },
        "criterion_by_domain_and_lead": {
            method: {
                domain: all(
                    row["within_3pp"]
                    for row in domains
                    if row["domain"] == domain
                    and row["method"] == method
                    and row["lead"] != "all"
                )
                for domain in domain_names
            }
            for method in METHODS
        },
        "crps": [row for row in crps if row["lead"] == "all"],
        "crps_non_degradation_all_series": {
            method: all(
                row["delta"] <= 0
                for row in crps
                if row["method"] == method and row["lead"] == "all"
            )
            for method in METHODS
        },
        "holdout": {
            "status": "reserved_unscored",
            "origins": sum(
                row["origin_count"]["final"] for row in frozen["datasets"].values()
            ),
            "scored_cells": 0,
        },
    }
    write_json(output / "report.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("source-run", "manifest", "split-file", "output"):
        parser.add_argument(f"--{arg}", required=True, type=Path)
    parser.add_argument("--export-quantiles", action="store_true")
    args = parser.parse_args()
    evaluate(
        args.source_run,
        args.manifest,
        args.split_file,
        args.output,
        export_quantiles=args.export_quantiles,
    )
    print(args.output / "report.json")


if __name__ == "__main__":
    main()
