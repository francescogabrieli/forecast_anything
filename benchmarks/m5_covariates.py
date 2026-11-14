"""M5 covariates aligned to the Phase 0 total and its right-endpoint calendar."""

from __future__ import annotations

import csv
import math
from collections import defaultdict
from datetime import UTC, date, datetime, time, timedelta
from itertools import groupby
from pathlib import Path
from statistics import fmean

from forecast_anything.evaluation.residual_correction import Covariate, as_of

DAY = timedelta(days=1)
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
STATES = ("CA", "TX", "WI")
# Regular holidays and observances computable in advance. This excludes sports
# fixtures and other events whose historical announcement dates are missing.
EVENTS = (
    "NewYear",
    "MartinLutherKingDay",
    "ValentinesDay",
    "PresidentsDay",
    "Easter",
    "Mother's day",
    "MemorialDay",
    "Father's day",
    "IndependenceDay",
    "LaborDay",
    "ColumbusDay",
    "Halloween",
    "VeteransDay",
    "Thanksgiving",
    "Christmas",
)


def read_calendar(path: Path, through: datetime) -> dict:
    """Map the trading date to the benchmark's next-midnight label."""
    rows = {}
    with path.open(newline="") as stream:
        for row in csv.DictReader(stream):
            end = datetime.combine(date.fromisoformat(row["date"]), time(), UTC) + DAY
            if end > through:
                break
            if rows and end != next(reversed(rows)) + DAY:
                raise ValueError("M5 calendar is not daily and contiguous")
            rows[end] = row
    return rows


def calendar_features(calendar: dict, origin: datetime, target: datetime) -> tuple:
    bucket = (target - DAY).date()
    annual = 2 * math.pi * (bucket.timetuple().tm_yday - 1) / 365.2425
    flags = [
        event in (calendar[target]["event_name_1"], calendar[target]["event_name_2"])
        for event in EVENTS
    ]
    special = []
    for offset in (-1, 1):
        day = bucket + offset * DAY
        special.extend(
            (
                (day.month, day.day) == (12, 25),
                day.month == 11 and day.weekday() == 3 and 22 <= day.day <= 28,
            )
        )
    values = (
        *(float(bucket.weekday() == day) for day in range(6)),
        math.sin(annual),
        math.cos(annual),
        *(float(flag) for flag in (*flags, *special)),
    )
    return as_of(Covariate(target, EPOCH, values), origin, target)


def read_item_stores(path: Path) -> set[tuple[str, str]]:
    """Read only row identifiers from the pinned sales universe."""
    with path.open(newline="") as stream:
        reader = csv.reader(stream)
        header = next(reader)
        store, item = header.index("store_id"), header.index("item_id")
        return {(row[store], row[item]) for row in reader}


def completed_weeks(calendar: dict) -> dict[str, datetime]:
    """Return availability at the end of each complete archived sale week."""
    weeks = {}
    for week, entries in groupby(calendar, key=lambda day: calendar[day]["wm_yr_wk"]):
        days = list(entries)
        if len(days) == 7:
            weeks[week] = days[-1]
    return weeks


def read_price_history(path: Path, weeks: dict, universe: set) -> dict:
    """Summarize exact item-store matches without using sales as weights."""
    totals = defaultdict(lambda: [0.0, 0, 0, 0])
    prior_week = dict(zip(list(weeks)[1:], list(weeks)[:-1], strict=True))
    # The pinned file is grouped by item-store, keeping only one item's prices in memory.
    with path.open(newline="") as stream:
        groups = groupby(
            csv.DictReader(stream), key=lambda row: (row["store_id"], row["item_id"])
        )
        for key, records in groups:
            if key not in universe:
                raise ValueError("M5 price item-store is outside the sales universe")
            prices = {}
            for row in records:
                week = row["wm_yr_wk"]
                if week not in weeks:
                    continue
                price = float(row["sell_price"])
                if not math.isfinite(price) or price <= 0 or week in prices:
                    raise ValueError("invalid or duplicate M5 item-store-week price")
                prices[week] = price
            for week, price in prices.items():
                summary = totals[week]
                summary[0] += price
                summary[1] += 1
                previous = prices.get(prior_week.get(week))
                if previous is not None:
                    summary[2] += 1
                    summary[3] += price < previous
    return {
        end: (total / count, count / len(universe), cuts / paired if paired else 0.0)
        for week, end in weeks.items()
        if week in totals
        for total, count, paired, cuts in (totals[week],)
    }


def price_features(history: dict, origin: datetime) -> tuple:
    end = max((day for day in history if day <= origin), default=None)
    if end is None:
        return (0.0, 0.0, 0.0, 0.0)
    return (*as_of(Covariate(end, end, history[end]), origin, end), 1.0)


def external_features(
    calendar: dict, price: tuple, origin: datetime, target: datetime
) -> tuple:
    snap = tuple(float(calendar[target][f"snap_{state}"]) for state in STATES)
    # SNAP is a published recurring schedule, represented as such in this replay.
    return (*as_of(Covariate(target, EPOCH, snap), origin, target), *price)


def known_sales_features(history: tuple) -> tuple:
    return (fmean(history[-7:]), fmean(history[-28:]))
