"""Build the rounds of the site's "Beat the model" page.

Each round freezes a public series at a cutoff, keeps what a player may see,
asks the pinned Timestral 28M provider for the days that follow, and stores
what actually happened next to it. The model reads up to two years of history
available at the cutoff, with the public connector's two-day availability rule.

Cutoffs follow a rule fixed before looking at any score: for a yearly event,
two weeks before its latest occurrence; for an everyday series, the last day of
a month. Do not move a cutoff to make a round easier or harder.

Needs the Timestral weights in the local Hugging Face cache and the network:

  uv run --locked --extra timestral python scripts/build_play_data.py \
      site/src/play-data.json

It is not part of routine checks.
"""

from __future__ import annotations

import argparse
import json
import urllib.request
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from forecast_anything.contracts import ForecastRequest, Observation
from forecast_anything.providers.configuration import pinned_timestral_provider
from forecast_anything.temporal import freeze

DELAY = timedelta(days=2)  # The public connector's availability delay.
SHOWN = 42
HORIZON = 21
CONTEXT = timedelta(days=730)
AGENT = {"User-Agent": "forecast-play-data/1.0"}
WIKI = (
    "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
    "en.wikipedia/all-access/user/{article}/daily/{start:%Y%m%d}/{end:%Y%m%d}"
)
NPM = "https://api.npmjs.org/downloads/range/{start}:{end}/{package}"

# (id, kind, target, title, question, unit, cutoff: last day the player sees,
# chart ceiling: uneven headroom, so the axis does not give the answer away)
ROUNDS = (
    ("halloween", "wiki", "Halloween", "Halloween",
     "Wikipedia views of “Halloween”. It is mid October 2026.", "views",
     date(2026, 10, 17), 300_000),
    ("python", "wiki", "Python_(programming_language)", "Python",
     "Wikipedia views of the Python language. An ordinary spring, 2026.", "views",
     date(2026, 3, 31), 8_000),
    ("valentine", "wiki", "Valentine's_Day", "Valentine's Day",
     "Wikipedia views of “Valentine's Day”. It is the end of January 2026.", "views",
     date(2026, 1, 31), 500_000),
    ("react", "npm", "react", "React",
     "Daily npm downloads of React. An ordinary summer, 2026.", "downloads",
     date(2026, 6, 30), 36_000_000),
    ("christmas", "wiki", "Christmas", "Christmas",
     "Wikipedia views of “Christmas”. It is early December 2025.", "views",
     date(2025, 12, 11), 160_000),
)  # fmt: skip


def fetch(url: str) -> dict:
    request = urllib.request.Request(url, headers=AGENT)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def series(kind: str, target: str, start: date, end: date) -> dict[date, int]:
    if kind == "wiki":
        url = WIKI.format(article=target, start=start, end=end)
        return {
            datetime.strptime(item["timestamp"][:8], "%Y%m%d").date(): item["views"]
            for item in fetch(url)["items"]
        }
    values: dict[date, int] = {}
    while start <= end:  # npm serves at most 18 months per request.
        stop = min(end, start + timedelta(days=364))
        for row in fetch(NPM.format(start=start, end=stop, package=target))[
            "downloads"
        ]:
            if row["downloads"]:  # Zero marks a day npm's counter was down.
                values[date.fromisoformat(row["day"])] = row["downloads"]
        start = stop + timedelta(days=1)
    return values


def midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def build(provider, spec: tuple) -> dict:
    key, kind, target, title, question, unit, cutoff, ceiling = spec
    values = series(kind, target, cutoff - CONTEXT, cutoff + timedelta(days=HORIZON))
    shown = [cutoff - timedelta(days=SHOWN - 1 - i) for i in range(SHOWN)]
    later = [cutoff + timedelta(days=i + 1) for i in range(HORIZON)]
    missing = [day for day in shown + later if day not in values]
    if missing:
        raise SystemExit(f"{key}: no value for {missing}")
    observations = tuple(
        Observation(
            series_id=key,
            event_time=midnight(day),
            available_at=midnight(day) + DELAY,
            revision="published",
            value=float(value),
            unit=unit,
        )
        for day, value in sorted(values.items())
        if day <= cutoff
    )
    result = provider.forecast(
        ForecastRequest(
            snapshot=freeze(observations, midnight(cutoff) + DELAY),
            horizon=HORIZON,
            frequency="1d",
            known_future=None,
            options={},
        )
    )
    if result.timestamps[0].date() != later[0]:
        raise SystemExit(f"{key}: forecast starts on {result.timestamps[0]}")
    quantiles = result.quantiles or {}
    return {
        "id": key,
        "title": title,
        "question": question,
        "unit": unit,
        "source": "npm" if kind == "npm" else "Wikimedia",
        "cutoff": cutoff.isoformat(),
        "ceiling": ceiling,
        "shown": [values[day] for day in shown],
        "actual": [values[day] for day in later],
        "low": [round(v) for v in quantiles["0.1"][0]],
        "median": [round(v) for v in quantiles["0.5"][0]],
        "high": [round(v) for v in quantiles["0.9"][0]],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    provider = pinned_timestral_provider("28m")
    provider.verify_cached_model()
    rounds = [build(provider, spec) for spec in ROUNDS]
    payload = {"model": provider.capabilities().provider_revision, "rounds": rounds}
    args.out.write_text(json.dumps(payload, separators=(",", ":")) + "\n")
    for item in rounds:
        error = sum(
            abs(a - m) for a, m in zip(item["actual"], item["median"], strict=True)
        )
        print(f"{item['id']}: model mean error {error / HORIZON:,.0f} {item['unit']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
