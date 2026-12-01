"""Build the site's hero plate from real Timestral forecasts of a public series.

For every cutoff on the plate's scale, freeze the series at that cutoff with the
public connector's availability rule (a day is usable two days after it starts),
ask the pinned Timestral 28M provider for a forecast, and keep its quantiles.
The values that arrived after each cutoff are the provider's current data.

Needs the Timestral weights in the local Hugging Face cache and a raw series
file written by the public demo protocol, for example:

  uv run --locked --extra dev python scripts/build_site_plate.py \
      .local/demo-series/raw/npm_vite.json site/src/plate-data.json

It reads no network and is not part of routine checks. npm reports 0 downloads
for every package on days its counter was down (14, 19 and 20 October 2026), so
a zero is kept as a missing value: never shown as an outcome, never counted.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from forecast_anything.contracts import ForecastRequest, Observation
from forecast_anything.providers.configuration import pinned_timestral_provider
from forecast_anything.temporal import freeze

DELAY = timedelta(days=2)  # The public connector's availability delay.
HORIZON = 42
MIN_CUT = 18
MAX_CUT = 78
SCALE = 1000  # Values are stored in thousands to keep the page small.
LEVELS = ("0.1", "0.2", "0.3", "0.4", "0.5", "0.6", "0.7", "0.8", "0.9")


def midnight(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, tzinfo=UTC)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("raw", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--label", default="npm downloads of vite")
    args = parser.parse_args(argv)

    raw = json.loads(args.raw.read_text())
    rows = [(date.fromisoformat(r["date"]), r["value"]) for r in raw["rows"]]
    rows.sort()
    observations = tuple(
        Observation(
            series_id=raw["provider"],
            event_time=midnight(day),
            available_at=midnight(day) + DELAY,
            revision="published",
            value=float(value) if value else None,
            unit="downloads",
        )
        for day, value in rows
    )
    # The plate shows the last MAX_CUT + HORIZON + 1 days, so every cutoff has
    # all of its later values.
    shown = rows[-(MAX_CUT + HORIZON + 1) :]
    first = shown[0][0]
    provider = pinned_timestral_provider("28m")
    provider.verify_cached_model()
    cuts = []
    for k in range(MIN_CUT, MAX_CUT + 1):
        last_day = first + timedelta(days=k)
        as_of = midnight(last_day) + DELAY
        snapshot = freeze(observations, as_of)
        result = provider.forecast(
            ForecastRequest(
                snapshot=snapshot,
                horizon=HORIZON,
                frequency="1d",
                known_future=None,
                options={},
            )
        )
        quantiles = result.quantiles or {}
        missing = [level for level in LEVELS if level not in quantiles]
        if missing:
            raise SystemExit(f"provider returned no quantiles for {missing}")
        start = result.timestamps[0].date()
        if start != last_day + timedelta(days=1):
            raise SystemExit(f"forecast for cut {k} starts on {start}")
        cuts.append(
            {
                "cut": k,
                "as_of": as_of.isoformat().replace("+00:00", "Z"),
                "quantiles": [
                    [round(v / SCALE) for v in quantiles[q][0]] for q in LEVELS
                ],
            }
        )
        print(f"cut {k} ({last_day}) done", flush=True)
    payload = {
        "label": args.label,
        "provider": raw["provider"],
        "fetched_at": raw.get("fetched_at_utc"),
        "model": provider.capabilities().provider_revision,
        "availability_delay_days": DELAY.days,
        "horizon": HORIZON,
        "levels": [float(q) for q in LEVELS],
        "first_day": first.isoformat(),
        "scale": SCALE,
        "values": [round(value / SCALE) if value else None for _, value in shown],
        "cuts": cuts,
    }
    args.out.write_text(json.dumps(payload, separators=(",", ":")) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
