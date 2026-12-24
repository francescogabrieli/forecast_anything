"""Daily downloads of one Rust crate, summed over all its versions."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from ..contracts import DomainError
from .public_values import count, day, invalid_data


def crates_target(target: str) -> str:
    """crates.io ignores case and treats "-" and "_" as equal; store one spelling."""
    name = target.strip()
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,63}", name):
        raise DomainError("invalid_public_target", {"provider": "crates_downloads"})
    return name.lower().replace("-", "_")


def crates_url(target: str) -> str:
    return f"https://crates.io/api/v1/crates/{target}/downloads"


def crates_rows(payload: Any, start: date, end: date) -> list[tuple[date, int | None]]:
    """Add the recent versions' rows to the total crates.io gives for the others."""
    meta = payload.get("meta") if isinstance(payload, dict) else None
    recent = payload.get("version_downloads") if isinstance(payload, dict) else None
    others = meta.get("extra_downloads") if isinstance(meta, dict) else None
    if not isinstance(recent, list) or not isinstance(others, list):
        raise invalid_data()
    parts: dict[tuple[date, int | None], int] = {}
    for items, per_version in ((recent, True), (others, False)):
        for item in items:
            if not isinstance(item, dict):
                raise invalid_data()
            version = count(item.get("version")) if per_version else None
            key = (day(item.get("date")), version)
            # Summing would hide a repeated row, so it is refused here.
            if key in parts:
                raise invalid_data()
            parts[key] = count(item.get("downloads"))
    totals: dict[date, int] = {}
    for (when, _), downloads in parts.items():
        if start <= when <= end:
            totals[when] = totals.get(when, 0) + downloads
    if not totals:
        return []
    # crates.io omits a day without a row; as a gap in the grid it would stop a
    # forecast, and nothing says it was a zero, so it is a missing value.
    first, last = min(totals), max(totals)
    days = (first + timedelta(days=n) for n in range((last - first).days + 1))
    return [(when, totals.get(when)) for when in days]
