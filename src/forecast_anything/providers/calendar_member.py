"""Pipeline member that gives a base forecaster generated calendar covariates.

At every origin the wrapper builds calendar covariates over the origin's history
and horizon, available at that origin, and passes them as known future data. The
pipeline uses the wrapper as a level-2 candidate; it never reads request-level
known future data through it.
"""

from __future__ import annotations

from datetime import UTC, timedelta

from ..contracts import Capabilities, DomainError, ForecastRequest, ForecastResult
from ..evaluation.calendar_covariates import calendar_snapshot
from .base import ForecastProvider, frequency_step


class CalendarCovariateMember:
    def __init__(self, name: str, base: ForecastProvider, *, holiday_calendar: str):
        self.name = name
        self.base = base
        self.holiday_calendar = holiday_calendar

    def capabilities(self) -> Capabilities:
        return self.base.capabilities().model_copy(
            update={"provider_id": self.name, "supports_known_future": False}
        )

    def forecast(self, request: ForecastRequest) -> ForecastResult:
        history = sorted(
            {item.event_time.astimezone(UTC) for item in request.snapshot.observations}
        )
        if not history:
            raise DomainError("empty_history", {})
        step = frequency_step(request.frequency)
        future = tuple(history[-1] + step * (k + 1) for k in range(request.horizon))
        snapshot = calendar_snapshot(
            (*history, *future),
            request.snapshot.as_of,
            hourly=step < timedelta(days=1),
            holiday_calendar=self.holiday_calendar,
            snapshot_id=f"calendar-{self.name}",
        )
        result = self.base.forecast(
            request.model_copy(update={"known_future": snapshot})
        )
        return result.model_copy(update={"provider_id": self.name})
