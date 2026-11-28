"""Joint sample paths for a forecast node that asks for them (product path, Phase 7).

A node opts in with options["joint_paths"] = {"method", "samples", "seed",
"seasonal_period"}. The runtime calls the provider without this option, then turns its
21 marginal quantile levels into joint paths. Dependence comes from seasonal naive error
panels of the snapshot history, usable only when observed and available by the as_of.
Timestral's own C1 panels need past forecasts, which a request does not carry, so C1
is not offered here.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from itertools import pairwise

import numpy as np

from ..contracts import DomainError, ForecastRequest, ForecastResult
from .history_panels import PANEL_CAP, build_grids, usable_panels
from .joint_samples import (
    DEFAULT_SAMPLES,
    MAX_SAMPLES,
    make_rng,
    sample_cells,
    support_digest,
)

JOINT_OPTION = "joint_paths"
PRODUCT_METHODS = {
    "seasonal_naive_gaussian_copula": "C2",
    "seasonal_naive_schaake": "C3",
}
DECLARED_LEVELS = tuple(
    round(level, 6)
    for level in (
        0.01,
        0.05,
        0.10,
        0.15,
        0.20,
        0.25,
        0.30,
        0.35,
        0.40,
        0.45,
        0.50,
        0.55,
        0.60,
        0.65,
        0.70,
        0.75,
        0.80,
        0.85,
        0.90,
        0.95,
        0.99,
    )
)
_ALLOWED_KEYS = {"method", "samples", "seed", "seasonal_period"}


class JointOptions:
    """Validated options of one joint_paths request."""

    def __init__(
        self, method: str, samples: int, seed: int, seasonal_period: int
    ) -> None:
        self.method = method
        self.samples = samples
        self.seed = seed
        self.seasonal_period = seasonal_period

    @property
    def candidate(self) -> str:
        return PRODUCT_METHODS[self.method]


def parse_joint_options(raw) -> JointOptions:
    """Validate options before any sampling; invalid input never reaches the sampler."""
    if not isinstance(raw, dict):
        raise DomainError("invalid_config", {"reason": "joint_paths must be an object"})
    unknown = sorted(set(raw) - _ALLOWED_KEYS)
    if unknown:
        raise DomainError("invalid_config", {"unknown_keys": unknown})
    method = raw.get("method")
    if method not in PRODUCT_METHODS:
        raise DomainError(
            "unsupported_joint_method",
            {"allowed": sorted(PRODUCT_METHODS), "reason": "C1 needs past forecasts"},
        )
    samples = raw.get("samples", DEFAULT_SAMPLES)
    if type(samples) is not int or not 0 < samples <= MAX_SAMPLES:
        raise DomainError("invalid_config", {"samples": "integer in (0, 10000]"})
    seed = raw.get("seed")
    if type(seed) is not int:
        raise DomainError("invalid_config", {"seed": "integer required"})
    period = raw.get("seasonal_period")
    if type(period) is not int or period < 1:
        raise DomainError(
            "invalid_config", {"seasonal_period": "positive integer required"}
        )
    return JointOptions(method, samples, seed, period)


def _step_seconds(observations) -> int:
    """Most common positive spacing between consecutive observations of any series."""
    by_series: dict[str, list[int]] = {}
    for item in observations:
        by_series.setdefault(item.series_id, []).append(
            int(item.event_time.timestamp())
        )
    spacing: Counter[int] = Counter()
    for times in by_series.values():
        times.sort()
        spacing.update(b - a for a, b in pairwise(times) if b > a)
    if not spacing:
        raise DomainError(
            "insufficient_joint_support", {"reason": "no regular history"}
        )
    return spacing.most_common(1)[0][0]


def _marginal_grid(base: ForecastResult, horizon: int) -> np.ndarray:
    """Quantile grid of shape (series * horizon, levels) in declared level order."""
    quantiles = base.quantiles or {}
    keyed = {round(float(key), 6): value for key, value in quantiles.items()}
    if tuple(sorted(keyed)) != tuple(sorted(DECLARED_LEVELS)):
        raise DomainError(
            "invalid_joint_support",
            {"reason": "the 21 declared marginal quantile levels are required"},
        )
    stacked = np.stack(
        [np.asarray(keyed[level], dtype=np.float64) for level in DECLARED_LEVELS],
        axis=-1,
    )
    series_count = stacked.shape[0]
    if stacked.shape[1] != horizon:
        raise DomainError("invalid_joint_support", {"reason": "horizon mismatch"})
    return stacked.reshape(series_count * horizon, len(DECLARED_LEVELS))


def apply_joint_paths(
    base: ForecastResult, request: ForecastRequest, raw_options
) -> ForecastResult:
    """Return the base point and marginals, plus joint paths with a shared sample group."""
    options = parse_joint_options(raw_options)
    as_of = request.snapshot.as_of
    observed = [
        item
        for item in request.snapshot.observations
        if item.value is not None and item.available_at <= as_of
    ]
    if not observed:
        raise DomainError(
            "insufficient_joint_support", {"reason": "no observed history"}
        )
    step = _step_seconds(observed)
    # The forecast origin is the last observed time, as the runtime's calendar rule states.
    origin = max(item.event_time for item in observed)
    origin_seconds = int(origin.timestamp())
    first = int(base.timestamps[0].timestamp()) - origin_seconds
    if first != step or any(
        int(b.timestamp()) - int(a.timestamp()) != step
        for a, b in pairwise(base.timestamps)
    ):
        raise DomainError(
            "invalid_joint_support",
            {"reason": "forecast grid must start one step after the last observation"},
        )
    by_series: dict[str, list[tuple[int, float | None, int]]] = {}
    for item in observed:
        by_series.setdefault(item.series_id, []).append(
            (
                int(item.event_time.timestamp()),
                item.value,
                int(item.available_at.timestamp()),
            )
        )
    missing = sorted(set(base.series_ids) - set(by_series))
    if missing:
        raise DomainError(
            "insufficient_joint_support", {"series_without_history": missing}
        )
    try:
        grids = build_grids({sid: by_series[sid] for sid in base.series_ids}, step)
    except ValueError as error:
        raise DomainError("invalid_joint_support", {"reason": str(error)}) from error
    horizon = len(base.timestamps)
    panels, usable = usable_panels(
        [grids[sid] for sid in base.series_ids],
        horizon=horizon,
        period=options.seasonal_period,
        as_of=origin_seconds,
        cap=PANEL_CAP,
    )
    grid = _marginal_grid(base, horizon)
    cells = sample_cells(
        grid,
        np.asarray(DECLARED_LEVELS, dtype=np.float64),
        options.candidate,
        samples=options.samples,
        rng=make_rng(options.seed),
        panels=panels,
    )
    series_count = len(base.series_ids)
    paths = tuple(
        tuple(
            tuple(float(x) for x in row)
            for row in sample.reshape(series_count, horizon)
        )
        for sample in cells
    )
    identity = hashlib.sha256(
        json.dumps(
            {
                "method": options.method,
                "provider": [base.provider_id, base.provider_revision],
                "point": base.point,
                "support": support_digest(panels),
                "origin": origin.isoformat(),
                "seed": options.seed,
                "samples": options.samples,
                "series": list(base.series_ids),
            },
            sort_keys=True,
            allow_nan=False,
        ).encode()
    ).hexdigest()
    return ForecastResult(
        provider_id=base.provider_id,
        provider_revision=base.provider_revision,
        series_ids=base.series_ids,
        timestamps=base.timestamps,
        units=base.units,
        point=base.point,
        quantiles=None,
        paths=paths,
        sample_group_id=identity,
        assumptions=(
            *base.assumptions,
            f"joint_method={options.method}",
            f"joint_samples={options.samples}",
            f"joint_seed={options.seed}",
            (
                f"joint_panels={panels.shape[0]}; usable={usable}; cap={PANEL_CAP}; "
                f"step_seconds={step}; source=snapshot history"
            ),
            f"joint_marginals_from={base.provider_id}@{base.provider_revision}",
        ),
    )


def joint_summary_from_assumptions(assumptions) -> tuple[str, int] | None:
    """Read (method, sample count) from the assumptions of a joint result, if present."""
    method = samples = None
    for text in assumptions:
        if text.startswith("joint_method="):
            method = text.partition("=")[2]
        if text.startswith("joint_samples="):
            value = text.partition("=")[2]
            samples = int(value) if value.isdigit() else None
    if method is None or samples is None:
        return None
    return method, samples
