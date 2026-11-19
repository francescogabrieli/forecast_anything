"""Phase 5 covariate sets for Timestral, built on the full history-plus-horizon grid.

cov_v2 on M5 is cov_v1 (SNAP and weekly price summaries) plus the M5 calendar
features. Price channels have no value in the history, as in cov_v1, because the
completed-week summaries are used only at the origin. Energy and Wikipedia use
the deterministic calendar of the product (forecast_anything.evaluation). Every
observation has available_at equal to the origin.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from forecast_anything.contracts import Observation, Snapshot
from forecast_anything.evaluation.calendar_covariates import calendar_snapshot
from forecast_anything.providers.base import frequency_step

from .m5_covariates import calendar_features, external_features, price_features
from .phase1b_data import ForecastJob
from .phase1b_m5_features import M5_COVARIATE_IDS, M5FeatureContext

M5_CALENDAR_IDS = tuple(f"m5_calendar_{index:02d}" for index in range(27))
M5_COV_V2_IDS = (*M5_COVARIATE_IDS, *M5_CALENDAR_IDS)
PRICE_COUNT = 4
CHRISTMAS_SEASON_ID = "calendar_christmas_season"
# Dataset -> covariate kinds computed in phase 5 (nocov is the existing forecast).
PLAN = {
    "m5_hierarchy": ("nocov", "cov_v2"),
    "energy_active": ("cov_v2",),
    "energy_reactive": ("cov_v2",),
    "wikipedia": ("cov_v2",),
}
MODELS = ("timestral_28m", "timestral_123m")


def provider_names(dataset: str) -> tuple[str, ...]:
    return tuple(
        f"{model}_{kind}" for model in MODELS for kind in PLAN.get(dataset, ())
    )


def kind_of(name: str) -> tuple[str, str]:
    """Split 'timestral_28m_cov_v2' into the model and the covariate kind."""
    kind = "cov_v2" if name.endswith("_cov_v2") else "nocov"
    return name[: -len(f"_{kind}")], kind


def channel_ids(dataset: str, kind: str) -> tuple[str, ...]:
    if kind == "nocov":
        return ()
    if dataset == "m5_hierarchy":
        return M5_COV_V2_IDS
    if dataset == "wikipedia":
        return (
            "calendar_weekday_sin",
            "calendar_weekday_cos",
            "calendar_annual_sin",
            "calendar_annual_cos",
            CHRISTMAS_SEASON_ID,
        )
    return (
        "calendar_weekday_sin",
        "calendar_weekday_cos",
        "calendar_annual_sin",
        "calendar_annual_cos",
        "calendar_hour_sin",
        "calendar_hour_cos",
        "calendar_holiday_fr",
    )


def _history_times(request) -> list[datetime]:
    return sorted(
        {item.event_time.astimezone(UTC) for item in request.snapshot.observations}
    )


def _christmas_season(when: datetime) -> float:
    """1 from 24 December through 1 January, both included."""
    return float((when.month, when.day) >= (12, 24) or (when.month, when.day) <= (1, 1))


def m5_cov_v2_snapshot(
    context: M5FeatureContext, job: ForecastJob, request
) -> Snapshot:
    observations = []
    for when in (*_history_times(request), *job.targets):
        if when not in context.calendar:
            raise ValueError(
                "M5 calendar does not cover the frozen history and horizon"
            )
        is_future = when > job.origin
        external = external_features(
            context.calendar,
            price_features(context.prices, job.origin)
            if is_future
            else (0.0,) * PRICE_COUNT,
            job.origin,
            when,
        )
        snap = external[:3]
        price = external[3:] if is_future else (None,) * PRICE_COUNT
        calendar = calendar_features(context.calendar, job.origin, when)
        values = (*snap, *price, *calendar)
        observations.extend(
            Observation(
                series_id=name,
                event_time=when,
                available_at=job.origin,
                revision="phase5-m5-cov-v2",
                value=None if value is None else float(value),
                unit="feature",
            )
            for name, value in zip(
                (*M5_COVARIATE_IDS, *M5_CALENDAR_IDS), values, strict=True
            )
        )
    return Snapshot(
        snapshot_id=f"phase5-m5-cov-v2-{job.partition}",
        as_of=job.origin,
        observations=tuple(observations),
        assumptions=(
            "M5 SNAP and calendar features known in advance; completed-week prices only at origin",
        ),
    )


def calendar_cov_v2_snapshot(job: ForecastJob, request) -> Snapshot:
    """Energy and Wikipedia: product calendar over history plus horizon."""
    hourly = frequency_step(job.frequency) < timedelta(days=1)
    holiday = "FR" if job.dataset.startswith("energy") else "none"
    times = (*_history_times(request), *job.targets)
    base = calendar_snapshot(
        times,
        job.origin,
        hourly=hourly,
        holiday_calendar=holiday,
        snapshot_id=f"phase5-{job.dataset}-cov-v2-{job.partition}",
    )
    if job.dataset != "wikipedia":
        return base
    extra = tuple(
        Observation(
            series_id=CHRISTMAS_SEASON_ID,
            event_time=when,
            available_at=job.origin,
            revision="phase5-wikipedia-cov-v2",
            value=_christmas_season(when),
            unit="feature",
        )
        for when in (item.astimezone(UTC) for item in times)
    )
    return base.model_copy(update={"observations": (*base.observations, *extra)})


def known_future_for(kind: str, job: ForecastJob, request, context):
    if kind == "nocov":
        return None
    if job.dataset == "m5_hierarchy":
        if context is None:
            raise ValueError("M5 covariates require the M5 feature context")
        return m5_cov_v2_snapshot(context, job, request)
    return calendar_cov_v2_snapshot(job, request)
