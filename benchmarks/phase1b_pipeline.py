"""Build the causal ablation forecast and score projections from replay artifacts."""

from __future__ import annotations

import hashlib
from collections import defaultdict

from forecast_anything.contracts import ForecastResult

from .phase1b_pipeline_calibration import (
    PIPELINES as CALIBRATED_PIPELINES,
)
from .phase1b_pipeline_calibration import (
    calibrate_pipeline_forecasts,
)
from .phase1b_pipeline_fit import (
    ENSEMBLES,
    RESIDUAL_VARIANTS,
    build_ensemble_forecasts,
    build_residual_forecasts,
)
from .phase1b_scoring import (
    holm_adjust,
    panel_bootstrap,
    panel_diebold_mariano,
    score_window,
    summarize,
)
from .phase5_auto import apply_pipeline_auto, build_pair_forecasts

BASE_VARIANTS = (
    "seasonal_naive",
    "timestral_28m",
    "timestral_123m",
    "ets",
    "theta",
    "autoarima",
)
VARIANTS = (
    *BASE_VARIANTS,
    *ENSEMBLES,
    *RESIDUAL_VARIANTS.values(),
    *CALIBRATED_PIPELINES.values(),
    "pipeline_auto",
)
COMPARATORS = ("seasonal_naive", "timestral_28m", "timestral_123m")


def _slice_forecast(forecast, index):
    return forecast.model_copy(
        update={
            "series_ids": (forecast.series_ids[index],),
            "units": (forecast.units[index],),
            "point": (forecast.point[index],) if forecast.point is not None else None,
            "quantiles": (
                {
                    level: (matrix[index],)
                    for level, matrix in forecast.quantiles.items()
                }
                if forecast.quantiles is not None
                else None
            ),
        }
    )


def _metric_rows(rows, *, allow_final=False):
    """Score every forecast per series. Only the guarded V1 holdout runner
    passes allow_final; every development path keeps the refusal."""
    scored = []
    for row in rows:
        forecasts = {
            name: ForecastResult.model_validate(payload)
            for name, payload in row["forecasts"].items()
        }
        for name, value in row.get("derived_forecasts", {}).items():
            forecasts[name] = ForecastResult.model_validate(value)
        for provider, forecast in forecasts.items():
            for series_index, series_id in enumerate(forecast.series_ids):
                context = row["series_context"][series_id]
                history = tuple(
                    float(item["value"])
                    for item in context["recent_history"]
                    if item["value"] is not None
                )
                actual = (tuple(float(value) for value in row["actual"][series_index]),)
                sliced = _slice_forecast(forecast, series_index)
                score = score_window(
                    sliced,
                    actual,
                    (history,),
                    row["period"],
                    (context["history_scale"],),
                )
                scored.append(
                    {
                        "dataset": row["dataset"],
                        "domain": row["domain"],
                        "horizon": row["horizon"],
                        "period": row["period"],
                        "stride": row["stride"],
                        "series_id": series_id,
                        "split": row["split"],
                        "origin": row["origin"],
                        "provider": provider,
                        "scores": score,
                    }
                )
    if not allow_final and any(row["split"] == "final" for row in scored):
        raise ValueError("final holdout score rows are forbidden")
    return scored


def _comparisons(rows, summary):
    grouped = defaultdict(list)
    for row in rows:
        if row["split"] == "selection":
            grouped[(row["domain"], row["horizon"])].append(row)
    comparisons = []
    for (domain, horizon), panel in grouped.items():
        stride = min(row["stride"] for row in panel)
        providers = sorted({row["provider"] for row in panel})
        for provider in providers:
            if provider in COMPARATORS:
                continue
            for comparator in COMPARATORS:
                boot = panel_bootstrap(
                    panel,
                    provider,
                    comparator,
                    "mase",
                    horizon=horizon,
                    stride=stride,
                    seed=int.from_bytes(
                        hashlib.sha256(
                            f"{domain}:{horizon}:{provider}:{comparator}".encode()
                        ).digest()[:4],
                        "big",
                    ),
                )
                dm = panel_diebold_mariano(
                    panel,
                    provider,
                    comparator,
                    "mase",
                    horizon=horizon,
                    stride=stride,
                )
                model = summary.get((domain, horizon, provider), {}).get("mase")
                reference = summary.get((domain, horizon, comparator), {}).get("mase")
                comparisons.append(
                    {
                        "domain": domain,
                        "horizon": horizon,
                        "provider": provider,
                        "comparator": comparator,
                        "mase": model,
                        "comparator_mase": reference,
                        "mase_improvement": None
                        if model is None or reference is None
                        else reference - model,
                        "bootstrap": boot,
                        "diebold_mariano": dm,
                    }
                )
    adjustments = defaultdict(list)
    for index, item in enumerate(comparisons):
        adjustments[(item["domain"], item["horizon"])].append(index)
    for indexes in adjustments.values():
        values = holm_adjust(
            [comparisons[index]["diebold_mariano"].get("p_value") for index in indexes]
        )
        for index, adjusted in zip(indexes, values, strict=True):
            comparisons[index]["holm_adjusted_p"] = adjusted
    return comparisons


def _selection_origin_counts(rows):
    origins = defaultdict(set)
    for row in rows:
        if row["split"] == "selection":
            origins[row["domain"]].add(row["origin"])
    return [
        {
            "domain": domain,
            "selection_origins": len(values),
            "status": "indicativo"
            if domain.startswith(
                (
                    "gift_",
                    "hospital",
                    "car_parts",
                    "m4_hourly",
                    "jena_weather",
                    "saugeenday",
                    "solar",
                    "us_births",
                )
            )
            and len(values) < 12
            else "",
        }
        for domain, values in sorted(origins.items())
    ]


def build_ablation(rows):
    """Score all component, ensemble, residual, and calibrated pipeline outputs."""
    rows = build_ensemble_forecasts(rows)
    rows = build_pair_forecasts(rows)
    residual_tuning = build_residual_forecasts(rows)
    calibration_tuning = calibrate_pipeline_forecasts(rows)
    auto_selection = apply_pipeline_auto(rows, calibration_tuning)
    scores = _metric_rows(rows)
    summary = summarize(scores)
    comparisons = _comparisons(scores, summary)
    return {
        "origin_scores": scores,
        "summary": summary,
        "comparisons": comparisons,
        "residual_tuning": residual_tuning,
        "calibration_tuning": calibration_tuning,
        "auto_selection": auto_selection,
        "origin_counts": _selection_origin_counts(rows),
        "pipeline_forecasts": [
            {
                "dataset": row["dataset"],
                "domain": row["domain"],
                "split": row["split"],
                "origin": row["origin"],
                "series_ids": row["series_ids"],
                "residual_correction_gate": row.get("residual_correction_gate", {}),
                "forecasts": {
                    name: row["derived_forecasts"][name]
                    for name in (
                        *RESIDUAL_VARIANTS.values(),
                        *CALIBRATED_PIPELINES.values(),
                        "pipeline_auto",
                    )
                    if name in row["derived_forecasts"]
                },
            }
            for row in rows
            if row["split"] == "selection"
        ],
    }


def stable_projection(report):
    """Return score and quantile outputs, excluding runtime measurements."""
    return {
        "scores": sorted(
            report["origin_scores"],
            key=lambda row: (
                row["dataset"],
                row["split"],
                row["origin"],
                row["series_id"],
                row["provider"],
            ),
        ),
        "summary": {
            "|".join(map(str, key)): value
            for key, value in sorted(report["summary"].items())
        },
        "tuning": {
            "residual": report["residual_tuning"],
            "calibration": report["calibration_tuning"],
            "pipeline_auto": report["auto_selection"],
        },
        "pipeline_forecasts": sorted(
            report["pipeline_forecasts"],
            key=lambda row: (
                row["dataset"],
                row["origin"],
                tuple(row["series_ids"]),
            ),
        ),
    }
