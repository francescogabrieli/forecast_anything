"""Phase 7 post-processing: joint composed quantities against B1, B2 and B3.

Development choices (the JOINT candidate per domain) use exploration units only.
Validation metrics are computed afterwards, on selection units where the chosen
candidate has support. Holdout rows are rejected by the loader, never read.

Run: python -m benchmarks.phase7_joint --artifacts <phase5 forecast_artifacts.jsonl> \
     --output <directory>
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path

import numpy as np

from forecast_anything.contracts import DomainError
from forecast_anything.evaluation.paired_bootstrap import block_bootstrap
from forecast_anything.uncertainty.history_panels import PANEL_CAP
from forecast_anything.uncertainty.joint_samples import (
    CANDIDATES,
    DEFAULT_SAMPLES,
    MIN_PANELS,
    make_rng,
    sample_cells,
)

from .phase1b_scoring import holm_adjust
from .phase7_metrics import (
    brier,
    central_hits,
    comonotone_samples,
    crps_sample,
    independent_samples,
    wilson_interval,
)
from .phase7_units import (
    LEVELS,
    PRIMARY_DOMAINS,
    event_maxima,
    group_index,
    history_panels,
    load_units,
    timestral_prior_panels,
)
from .phase7b_store import TimestralPanelStore
from .scoring import diebold_mariano

SAMPLES = DEFAULT_SAMPLES
SEED = 20261121
BOOTSTRAP_SAMPLES = 2000
MIN_COMMON_UNITS = 8
ELIGIBLE_FRACTION = 0.5
EVENT_PERCENTILE = 75.0
COVERAGE_RANGE = (0.77, 0.83)
V2_MIN_DOMAINS = 3
CANDIDATE_ORDER = ("C2", "C3", "C1")
BASELINES = ("B1", "B2", "B3")


def _score(total_samples, observation, event_samples, event_threshold, scale):
    """Scores for one method on one unit; event_samples is (samples, steps)."""
    peak = np.max(event_samples, axis=1)
    probability = float(np.mean(peak > event_threshold))
    raw = crps_sample(total_samples, observation)
    return {
        "crps_raw": raw,
        "crps_scaled": raw / scale,
        "event_probability": probability,
    }


def _point_score(total_point, observation, point_steps, event_threshold, scale):
    raw = abs(total_point - observation)
    peak = float(np.max(point_steps))
    return {
        "crps_raw": raw,
        "crps_scaled": raw / scale,
        "event_probability": 1.0 if peak > event_threshold else 0.0,
    }


def c1_panels(unit, group_units, store):
    """C1 panels: the phase 7b store, plus artifact panels for origins the store lacks."""
    if store is None:
        return timestral_prior_panels(unit, group_units)
    rows, origins, _ = store.panels(
        unit.dataset, unit.series, unit.horizon, unit.origin
    )
    pairs = list(zip(origins, rows, strict=True))
    held = set(origins)
    for other in group_units:
        if other.origin >= unit.origin or other.matured_at > unit.origin:
            continue
        if other.origin in held:
            continue
        pairs.append((other.origin, other.timestral_error))
    if not pairs:
        return None
    pairs.sort(key=lambda item: item[0])
    return np.vstack([row for _, row in pairs[-PANEL_CAP:]])


def c1_support(units_by_domain, store) -> dict:
    """Unit counts with C1 support, per domain and split, before any metric is computed."""
    summary = {}
    for name in PRIMARY_DOMAINS:
        counts = {"exploration": [0, 0], "selection": [0, 0]}
        for group_units in group_index(units_by_domain[name]).values():
            for unit in group_units:
                panels = c1_panels(unit, group_units, store)
                counts[unit.split][0] += 1
                counts[unit.split][1] += int(
                    panels is not None and panels.shape[0] >= MIN_PANELS
                )
        summary[name] = {
            split: {"units": units, "c1_supported": supported}
            for split, (units, supported) in counts.items()
        }
    return summary


def diagnostic_candidates(selection: list[dict]) -> dict:
    """Per-candidate selection metrics for every candidate. Diagnostic only, never used for choices."""
    summary = {"diagnostic_only": True}
    for name in CANDIDATES:
        supported = [
            result for result in selection if result["supported"][name] is None
        ]
        if not supported:
            summary[name] = {"units": 0}
            continue
        scores = [result["methods"][name] for result in supported]
        summary[name] = {
            "units": len(supported),
            "mean_scaled_crps": _mean([score["crps_scaled"] for score in scores]),
            "coverage80_rate": sum(1 for score in scores if score["hits"][0.8])
            / len(scores),
            "brier_event": _mean(
                [
                    brier(score["event_probability"], result["outcome"])
                    for score, result in zip(scores, supported, strict=True)
                ]
            ),
        }
    return summary


def evaluate_unit(
    unit,
    domain_id: int,
    unit_id: int,
    group_units,
    threshold: float,
    histories,
    store=None,
) -> dict:
    """Score every candidate and baseline on one unit; candidates record support."""
    timestral_panels = c1_panels(unit, group_units, store)
    seasonal_panels, seasonal_usable = history_panels(unit, histories)
    series_count = unit.actual.shape[0]
    horizon = unit.horizon
    observation = float(unit.actual.sum())
    outcome = int(event_maxima(unit) > threshold)
    methods, supported = {}, {}
    for candidate in CANDIDATES:
        panels = timestral_panels if candidate == "C1" else seasonal_panels
        try:
            cell_samples = sample_cells(
                unit.grid,
                LEVELS,
                candidate,
                samples=SAMPLES,
                rng=make_rng(SEED, domain_id, unit_id),
                panels=panels,
            )
        except DomainError as error:
            supported[candidate] = error.code
            continue
        supported[candidate] = None
        methods[candidate] = _score(
            cell_samples.sum(axis=1),
            observation,
            cell_samples.reshape(SAMPLES, series_count, horizon).sum(axis=1),
            threshold,
            unit.scale,
        )
        methods[candidate]["hits"] = central_hits(cell_samples.sum(axis=1), observation)
    b1 = comonotone_samples(LEVELS, unit.grid, SAMPLES)
    b2 = independent_samples(
        LEVELS, unit.grid, SAMPLES, make_rng(SEED, domain_id, unit_id)
    )
    for name, cell_samples in (("B1", b1), ("B2", b2)):
        methods[name] = _score(
            cell_samples.sum(axis=1),
            observation,
            cell_samples.reshape(SAMPLES, series_count, horizon).sum(axis=1),
            threshold,
            unit.scale,
        )
        methods[name]["hits"] = central_hits(cell_samples.sum(axis=1), observation)
    point = unit.median
    methods["B3"] = _point_score(
        float(point.sum()),
        observation,
        point.reshape(series_count, horizon).sum(axis=0),
        threshold,
        unit.scale,
    )
    return {
        "key": unit.key,
        "group": unit.group,
        "origin": unit.origin.isoformat(),
        "series_count": int(series_count),
        "horizon": int(horizon),
        "stride": int(unit.stride),
        "scale": float(unit.scale),
        "outcome": outcome,
        "supported": supported,
        "panels": {
            "timestral_used": 0
            if timestral_panels is None
            else int(timestral_panels.shape[0]),
            "seasonal_usable": int(seasonal_usable),
            "seasonal_used": int(seasonal_panels.shape[0]),
        },
        "methods": methods,
    }


def _mean(values):
    values = [value for value in values if value is not None]
    return float(np.mean(values)) if values else None


def choose_joint(exploration: list[dict]) -> tuple[str | None, dict]:
    """Pick the JOINT candidate on exploration units only; ties go to the simplest."""
    total = len(exploration)
    eligible = []
    counts = {}
    for name in CANDIDATES:
        count = sum(1 for result in exploration if result["supported"][name] is None)
        counts[name] = count
        if total and count > 0 and count >= ELIGIBLE_FRACTION * total:
            eligible.append(name)
    common = [
        result
        for result in exploration
        if eligible and all(result["supported"][name] is None for name in eligible)
    ]
    info = {
        "exploration_units": total,
        "supported_units": counts,
        "eligible": eligible,
        "common_units": len(common),
    }
    if not eligible or len(common) < MIN_COMMON_UNITS:
        info["reason"] = "insufficient_common_support"
        return None, info
    means = {
        name: _mean([result["methods"][name]["crps_scaled"] for result in common])
        for name in eligible
    }
    info["mean_scaled_crps_common"] = means
    best = min(eligible, key=lambda name: (means[name], CANDIDATE_ORDER.index(name)))
    info["reason"] = "lowest_mean_scaled_crps"
    return best, info


def _metrics(results, method: str, base_rate: float) -> dict:
    scores = [result["methods"][method] for result in results]
    briers = [
        brier(score["event_probability"], result["outcome"])
        for score, result in zip(scores, results, strict=True)
    ]
    summary = {
        "units": len(results),
        "mean_scaled_crps": _mean([score["crps_scaled"] for score in scores]),
        "mean_raw_crps": _mean([score["crps_raw"] for score in scores]),
        "brier_event": _mean(briers),
    }
    if method != "B3":
        summary["brier_historical_frequency"] = _mean(
            [brier(base_rate, result["outcome"]) for result in results]
        )
        coverage = {}
        for level in (0.5, 0.8, 0.9):
            hits = sum(1 for score in scores if score["hits"][level])
            low, high = wilson_interval(hits, len(scores))
            coverage[str(level)] = {
                "hits": hits,
                "units": len(scores),
                "rate": hits / len(scores),
                "wilson_95": [low, high],
            }
        summary["coverage"] = coverage
    return summary


def _comparison(results, joint: str, baseline: str, horizon: int, stride: int) -> dict:
    paired: dict[str, list] = {}
    for result in results:
        paired.setdefault(result["group"], []).append(
            (
                result["origin"],
                result["methods"][joint]["crps_scaled"],
                result["methods"][baseline]["crps_scaled"],
            )
        )
    for values in paired.values():
        values.sort(key=lambda item: item[0])
    bootstrap = block_bootstrap(
        paired, horizon=horizon, stride=stride, seed=SEED, samples=BOOTSTRAP_SAMPLES
    )
    by_origin: dict[str, list] = {}
    for result in results:
        by_origin.setdefault(result["origin"], []).append(
            (
                result["methods"][joint]["crps_scaled"],
                result["methods"][baseline]["crps_scaled"],
            )
        )
    origins = sorted(by_origin)
    joint_losses = [
        float(np.mean([pair[0] for pair in by_origin[origin]])) for origin in origins
    ]
    base_losses = [
        float(np.mean([pair[1] for pair in by_origin[origin]])) for origin in origins
    ]
    dm = diebold_mariano(joint_losses, base_losses, horizon=horizon, stride=stride)
    return {
        "baseline": baseline,
        "relative_skill": bootstrap.get("relative_skill"),
        "relative_skill_lower": bootstrap.get("relative_skill_lower"),
        "diebold_mariano_p": dm.get("p_value"),
        "holm_adjusted_p": None,
    }


def _domain_report(
    name: str, units: list, threshold: float, domain_id: int, histories, store=None
) -> dict:
    grouped = group_index(units)
    results = []
    unit_id = 0
    for group in sorted(grouped):
        group_units = grouped[group]
        for unit in group_units:
            results.append(
                (
                    unit,
                    evaluate_unit(
                        unit,
                        domain_id,
                        unit_id,
                        group_units,
                        threshold,
                        histories,
                        store,
                    ),
                )
            )
            unit_id += 1
    rows = [
        [
            result["key"],
            result["supported"],
            {m: result["methods"][m]["crps_scaled"] for m in sorted(result["methods"])},
        ]
        for _, result in results
    ]
    unit_digest = hashlib.sha256(
        json.dumps(rows, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()
    exploration = [result for unit, result in results if unit.split == "exploration"]
    selection = [result for unit, result in results if unit.split == "selection"]
    base_rate = (
        float(np.mean([result["outcome"] for result in exploration]))
        if exploration
        else 0.0
    )
    joint, choice = choose_joint(exploration)
    entry = {
        "threshold": threshold,
        "unit_digest": unit_digest,
        "event_base_rate_exploration": base_rate,
        "choice": choice,
        "joint_candidate": joint,
        "joint_candidate_name": CANDIDATES.get(joint) if joint else None,
        "selection_units_total": len(selection),
    }
    entry["diagnostic_selection_candidates"] = diagnostic_candidates(selection)
    if joint is None:
        entry["evaluated_units"] = 0
        entry["passes_v2"] = False
        return entry
    evaluated = [result for result in selection if result["supported"][joint] is None]
    for result in evaluated:
        result["methods"]["JOINT"] = result["methods"][joint]
    entry["evaluated_units"] = len(evaluated)
    horizon = int(evaluated[0]["horizon"]) if evaluated else 0
    stride = min((int(result["stride"]) for result in evaluated), default=1)
    metrics = {"JOINT": _metrics(evaluated, "JOINT", base_rate)}
    for baseline in ("B1", "B2", "B3"):
        metrics[baseline] = _metrics(evaluated, baseline, base_rate)
    entry["metrics"] = metrics
    comparisons = [
        _comparison(evaluated, "JOINT", baseline, horizon, stride)
        for baseline in BASELINES
    ]
    adjusted = holm_adjust([item["diebold_mariano_p"] for item in comparisons])
    for item, value in zip(comparisons, adjusted, strict=True):
        item["holm_adjusted_p"] = value
    entry["comparisons"] = comparisons
    coverage80 = metrics["JOINT"]["coverage"]["0.8"]["rate"] if evaluated else None
    lower_ok = all(
        item["relative_skill_lower"] is not None and item["relative_skill_lower"] > 0
        for item in comparisons
    )
    coverage_ok = (
        coverage80 is not None and COVERAGE_RANGE[0] <= coverage80 <= COVERAGE_RANGE[1]
    )
    entry["criterion_v2"] = {
        "a_joint_beats_every_baseline_lower_above_zero": lower_ok,
        "b_coverage80_in_range": coverage_ok,
        "coverage80_rate": coverage80,
    }
    entry["passes_v2"] = bool(lower_ok and coverage_ok)
    return entry


def _projection_digest(domains: dict) -> str:
    rows = []
    for name in sorted(domains):
        entry = domains[name]
        rows.append(
            {
                "domain": name,
                "unit_digest": entry.get("unit_digest"),
                "choice": entry.get("choice"),
                "joint": entry.get("joint_candidate"),
                "metrics": entry.get("metrics"),
            }
        )
    return hashlib.sha256(
        json.dumps(rows, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def _file_digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run(
    artifacts: Path, data_dir: Path, output: Path, timestral_panels: Path | None = None
) -> dict:
    units, histories = load_units(artifacts, data_dir)
    store = TimestralPanelStore(timestral_panels) if timestral_panels else None
    coincidence = store.coincidence(artifacts) if store is not None else None
    if coincidence is not None:
        mismatched = {
            dataset: entry["mismatched_values"]
            for dataset, entry in coincidence.items()
            if entry.get("mismatched_values", 0) > 0
        }
        if mismatched:
            raise RuntimeError(
                f"C1 coincidence with phase5 artifacts fails tolerance; stop before metrics: {mismatched}"
            )
    support = c1_support(units, store)
    output.mkdir(parents=True, exist_ok=True)
    (output / "c1_support.json").write_text(
        json.dumps(support, indent=2, sort_keys=True) + "\n"
    )
    domains = {}
    for domain_id, name in enumerate(PRIMARY_DOMAINS):
        exploration_units = [
            unit for unit in units[name] if unit.split == "exploration"
        ]
        maxima = [event_maxima(unit) for unit in exploration_units]
        threshold = (
            float(np.percentile(maxima, EVENT_PERCENTILE)) if maxima else float("nan")
        )
        domains[name] = _domain_report(
            name, units[name], threshold, domain_id, histories, store
        )
    passed = sorted(name for name, entry in domains.items() if entry.get("passes_v2"))
    report = {
        "schema_version": 1,
        "phase": "fase7-joint-uncertainty",
        "c1_source": (
            "phase7b historical checkpoint plus phase5 artifacts for origins the checkpoint lacks"
            if store is not None
            else "phase5 artifacts only"
        ),
        "timestral_panel_identity": store.identity if store is not None else None,
        "c1_coincidence_with_artifacts": coincidence,
        "artifacts_sha256": _file_digest(artifacts),
        "samples": SAMPLES,
        "seed": SEED,
        "bootstrap_samples": BOOTSTRAP_SAMPLES,
        "min_panels": MIN_PANELS,
        "panel_cap": PANEL_CAP,
        "seasonal_panel_source": "prepared history, one frequency unit step, overlapping",
        "timestral_panel_source": "phase5 artifacts, matured origins",
        "generated_at": datetime.now().astimezone().isoformat(),
        "holdout_forecasts": 0,
        "holdout_score_rows": 0,
        "domains": domains,
        "criterion_v2": {
            "passed": len(passed) >= V2_MIN_DOMAINS,
            "domains_passed": passed,
            "minimum_domains": V2_MIN_DOMAINS,
        },
        "projection_sha256": _projection_digest(domains),
    }
    output.mkdir(parents=True, exist_ok=True)
    (output / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=True) + "\n"
    )
    return report


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, default=Path(".local/phase1c/data"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--timestral-panels", type=Path, default=None)
    arguments = parser.parse_args(argv)
    report = run(
        arguments.artifacts,
        arguments.data_dir,
        arguments.output,
        arguments.timestral_panels,
    )
    print(
        json.dumps(
            {
                "projection_sha256": report["projection_sha256"],
                "v2": report["criterion_v2"]["passed"],
            }
        )
    )


if __name__ == "__main__":
    main()
