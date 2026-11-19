"""Deterministic calendar covariates shared by the product pipeline and the benchmark.

Every channel is a function of the timestamp alone, so it is known before the
origin. Snapshots cover history and horizon on one grid, with available_at equal
to the origin, as the Timestral covariate interface requires.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from math import cos, pi, sin

from ..contracts import Observation, Snapshot
from .holidays import is_holiday


def weekday_annual_components(target: datetime) -> tuple[float, float, float, float]:
    """Weekday and annual sine and cosine, shared with the residual corrector."""
    weekday = target.weekday()
    year_day = target.timetuple().tm_yday - 1
    return (
        sin(2 * pi * weekday / 7),
        cos(2 * pi * weekday / 7),
        sin(2 * pi * year_day / 365.25),
        cos(2 * pi * year_day / 365.25),
    )


def calendar_channels(
    target: datetime, *, hourly: bool, holiday_calendar: str
) -> dict[str, float]:
    """Named calendar channels for one timestamp; holiday channel only when enabled."""
    when = target.astimezone(UTC)
    week_sin, week_cos, year_sin, year_cos = weekday_annual_components(when)
    values = {
        "calendar_weekday_sin": week_sin,
        "calendar_weekday_cos": week_cos,
        "calendar_annual_sin": year_sin,
        "calendar_annual_cos": year_cos,
    }
    if hourly:
        values["calendar_hour_sin"] = sin(2 * pi * when.hour / 24)
        values["calendar_hour_cos"] = cos(2 * pi * when.hour / 24)
    if holiday_calendar != "none":
        values[f"calendar_holiday_{holiday_calendar.lower()}"] = float(
            is_holiday(when, holiday_calendar)
        )
    return values


def calendar_snapshot(
    times: Sequence[datetime],
    origin: datetime,
    *,
    hourly: bool,
    holiday_calendar: str,
    snapshot_id: str,
) -> Snapshot:
    """Calendar covariates on the given grid, each available at the origin."""
    if origin.utcoffset() is None or any(item.utcoffset() is None for item in times):
        raise ValueError("calendar covariates require timezone-aware timestamps")
    as_of = origin.astimezone(UTC)
    observations = []
    for time in times:
        when = time.astimezone(UTC)
        for name, value in calendar_channels(
            when, hourly=hourly, holiday_calendar=holiday_calendar
        ).items():
            observations.append(
                Observation(
                    series_id=name,
                    event_time=when,
                    available_at=as_of,
                    revision="calendar-v1",
                    value=value,
                    unit="feature",
                )
            )
    return Snapshot(
        snapshot_id=snapshot_id,
        as_of=as_of,
        observations=tuple(observations),
        assumptions=(
            "deterministic calendar covariates; fully known before the origin",
        ),
    )
