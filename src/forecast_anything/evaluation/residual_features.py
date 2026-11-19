"""Origin-safe calendar, history, residual, and known-future features."""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from math import cos, fsum, isfinite, pi, sin, sqrt
from statistics import fmean

from ..contracts import Observation, Snapshot
from .calendar_covariates import weekday_annual_components
from .holidays import HOLIDAY_CALENDARS, is_holiday
from .residual_correction import FeatureVector, Residual, residual_features


def _aware(*times: datetime) -> None:
    if any(value.utcoffset() is None for value in times):
        raise ValueError("feature availability checks require aware timestamps")


def _population_std(values: Sequence[float]) -> float:
    if not values:
        return 0.0
    mean = fmean(values)
    return sqrt(max(0.0, fsum((value - mean) ** 2 for value in values) / len(values)))


def seasonal_naive_scale(
    history: Sequence[Observation],
    *,
    series_id: str,
    origin: datetime,
    step: timedelta,
    period: int,
) -> float:
    """Return seasonal-naive in-sample MAE using only history mature at origin."""
    _aware(origin)
    if step <= timedelta(0) or type(period) is not int or period < 1:
        raise ValueError("seasonal scale requires a positive step and period")
    observations = {}
    for observation in history:
        event = observation.event_time.astimezone(UTC)
        if observation.series_id == series_id and event <= origin:
            observations[event] = observation
    history_values = []
    event = origin
    while event in observations:
        observation = observations[event]
        if (
            observation.available_at.astimezone(UTC) > origin
            or observation.value is None
        ):
            break
        history_values.append(float(observation.value))
        event -= step
    history_values.reverse()
    differences = [
        abs(history_values[index] - history_values[index - period])
        for index in range(period, len(history_values))
    ]
    scale = fmean(differences) if differences else 0.0
    return scale if isfinite(scale) and scale > 0 else 1.0


def _calendar_features(target: datetime, holiday_calendar: str) -> tuple[float, ...]:
    week_sin, week_cos, year_sin, year_cos = weekday_annual_components(target)
    month = target.month - 1
    return (
        week_sin,
        week_cos,
        year_sin,
        year_cos,
        sin(2 * pi * month / 12),
        cos(2 * pi * month / 12),
        float(target.weekday() >= 5),
        float(is_holiday(target, holiday_calendar)),
    )


def _history_features(
    history: Sequence[Observation],
    *,
    series_id: str,
    origin: datetime,
    step: timedelta,
    series_scale: float,
) -> tuple[float, ...]:
    values = {}
    for observation in history:
        event = observation.event_time.astimezone(UTC)
        available = observation.available_at.astimezone(UTC)
        if (
            observation.series_id == series_id
            and event <= origin
            and available <= origin
            and observation.value is not None
        ):
            values[event] = float(observation.value) / series_scale
    lags = [values.get(origin - index * step) for index in range(1, 29)]
    selected = [lags[index - 1] for index in (1, 7, 14, 28)]
    features = [0.0 if value is None else value for value in selected]
    for width in (7, 28):
        recent = [value for value in lags[:width] if value is not None]
        features.extend(
            (
                fmean(recent) if recent else 0.0,
                _population_std(recent),
                len(recent) / width,
            )
        )
    return tuple(features)


def _known_future_features(
    known_future: Snapshot | None,
    *,
    covariate_ids: tuple[str, ...],
    origin: datetime,
    target: datetime,
) -> tuple[float, ...]:
    if known_future is None:
        return (0.0,) * len(covariate_ids)
    selected = set(covariate_ids)
    values: dict[str, tuple[datetime, float]] = {}
    for observation in known_future.observations:
        if observation.series_id not in selected:
            continue
        available = observation.available_at.astimezone(UTC)
        event = observation.event_time.astimezone(UTC)
        if available > origin:
            raise ValueError("unavailable covariate at forecast origin")
        if event != target or observation.value is None:
            continue
        previous = values.get(observation.series_id)
        value = float(observation.value)
        if previous is None or available > previous[0]:
            values[observation.series_id] = (available, value)
        elif available == previous[0] and value != previous[1]:
            raise ValueError("conflicting known-future covariate values")
    return tuple(values.get(key, (origin, 0.0))[1] for key in covariate_ids)


def build_residual_features(
    history: Sequence[Observation],
    *,
    series_id: str,
    origin: datetime,
    target: datetime,
    step: timedelta,
    residuals: Sequence[Residual] = (),
    known_future: Snapshot | None = None,
    covariate_ids: tuple[str, ...] = (),
    holiday_calendar: str = "none",
    series_scale: float = 1.0,
    horizon: int = 1,
) -> FeatureVector:
    """Build one forecast-cell feature vector using only information mature at origin."""
    return build_residual_feature_grid(
        history,
        series_id=series_id,
        origin=origin,
        targets=(target,),
        step=step,
        residuals=residuals,
        known_future=known_future,
        covariate_ids=covariate_ids,
        holiday_calendar=holiday_calendar,
        series_scale=series_scale,
        horizon=horizon,
    )[0]


def build_residual_feature_grid(
    history: Sequence[Observation],
    *,
    series_id: str,
    origin: datetime,
    targets: Sequence[datetime],
    step: timedelta,
    residuals: Sequence[Residual] = (),
    known_future: Snapshot | None = None,
    covariate_ids: tuple[str, ...] = (),
    holiday_calendar: str = "none",
    series_scale: float = 1.0,
    horizon: int = 1,
) -> tuple[FeatureVector, ...]:
    """Build a horizon grid while sharing history and residual calculations."""
    _aware(origin, *targets)
    origin = origin.astimezone(UTC)
    target_grid = tuple(target.astimezone(UTC) for target in targets)
    if step <= timedelta(0) or any(target <= origin for target in target_grid):
        raise ValueError("targets must follow origin on a positive step")
    if len(set(covariate_ids)) != len(covariate_ids):
        raise ValueError("covariate ids must be unique")
    if not isfinite(series_scale) or series_scale <= 0:
        raise ValueError("series scale must be finite and positive")
    if type(horizon) is not int or horizon <= 0:
        raise ValueError("horizon must be a positive integer")
    if holiday_calendar not in HOLIDAY_CALENDARS:
        raise ValueError("unsupported holiday calendar")
    history_values = _history_features(
        history,
        series_id=series_id,
        origin=origin,
        step=step,
        series_scale=series_scale,
    )
    residual_values = residual_features(
        residuals,
        series_id=series_id,
        origin=origin,
        step=step,
        series_scale=series_scale,
    )
    return tuple(
        (
            *_calendar_features(target, holiday_calendar),
            *history_values,
            *residual_values,
            ((target - origin) / step) / horizon,
            *_known_future_features(
                known_future,
                covariate_ids=covariate_ids,
                origin=origin,
                target=target,
            ),
        )
        for target in target_grid
    )
