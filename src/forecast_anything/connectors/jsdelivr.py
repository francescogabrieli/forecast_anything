"""Daily jsDelivr CDN requests for the files of one npm package."""

from __future__ import annotations

from datetime import date
from typing import Any

from ..contracts import DomainError
from .public_values import count, day, invalid_data


def jsdelivr_url(target: str) -> str:
    return f"https://data.jsdelivr.com/v1/stats/packages/npm/{target}?period=year"


def jsdelivr_rows(payload: Any, start: date, end: date) -> list[tuple[date, int]]:
    hits = payload.get("hits") if isinstance(payload, dict) else None
    if not isinstance(hits, dict) or not {"rank", "total"} <= set(hits):
        raise invalid_data()
    dates = hits.get("dates")
    if not isinstance(dates, dict):
        raise invalid_data()
    rows = [(day(label), count(value)) for label, value in dates.items()]
    # jsDelivr answers 200 with a year of zeros for a package it does not know.
    # A real package without one request all year looks the same and is refused too.
    if count(hits["total"]) == 0 and hits["rank"] is None:
        raise DomainError("source_unavailable", {"reason": "public_target_not_found"})
    return [row for row in rows if start <= row[0] <= end]
