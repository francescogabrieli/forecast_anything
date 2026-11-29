"""Point-in-time M5 calendar, SNAP, and weekly price covariates."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from forecast_anything.contracts import Observation, Snapshot
from forecast_anything.providers.base import frequency_step

from .m5_covariates import (
    completed_weeks,
    external_features,
    price_features,
    read_calendar,
    read_item_stores,
    read_price_history,
)
from .phase1b_data import ForecastJob
from .prepare import digest, load_manifest

M5_COVARIATE_IDS = (
    "m5_snap_CA",
    "m5_snap_TX",
    "m5_snap_WI",
    "m5_price_mean",
    "m5_price_coverage",
    "m5_price_markdowns",
    "m5_price_present",
)


class M5FeatureContext:
    def __init__(self, calendar: dict, prices: dict):
        self.calendar = calendar
        self.prices = prices

    @classmethod
    def load(cls, manifest: Path, source_directory: Path, through: datetime):
        specification = load_manifest(manifest)
        config = specification["datasets"]["m5_hierarchy"]
        root = Path(source_directory) / config["source"]["directory"]
        calendar_path = root / "calendar.csv"
        sales_path = root / "sales_train_validation.csv"
        price_path = root / "sell_prices.csv"
        expected = config["source"]
        for path, key in (
            (calendar_path, "calendar_sha256"),
            (sales_path, "sales_train_validation_sha256"),
            (price_path, "sell_prices_sha256"),
        ):
            if digest(path) != expected[key]:
                raise ValueError(f"M5 feature source checksum mismatch: {path.name}")
        calendar = read_calendar(calendar_path, through)
        universe = read_item_stores(sales_path)
        prices = read_price_history(price_path, completed_weeks(calendar), universe)
        return cls(calendar, prices)

    def known_future(self, job: ForecastJob) -> Snapshot:
        if job.dataset != "m5_hierarchy":
            raise ValueError("M5 features can only be used with M5 jobs")
        observations = []
        for target in job.targets:
            if target not in self.calendar:
                raise ValueError("M5 future calendar does not cover the frozen target")
            values = external_features(
                self.calendar,
                price_features(self.prices, job.origin),
                job.origin,
                target,
            )
            observations.extend(
                Observation(
                    series_id=series_id,
                    event_time=target,
                    available_at=job.origin,
                    revision="phase1b-m5-known-v1",
                    value=float(value),
                    unit="feature",
                )
                for series_id, value in zip(M5_COVARIATE_IDS, values, strict=True)
            )
        return Snapshot(
            snapshot_id=f"phase1b-m5-known-{job.partition}",
            as_of=job.origin,
            observations=tuple(observations),
            assumptions=(
                "recurring SNAP calendar and completed-week price summary available at origin",
            ),
        )


def selection_target_end(specification: dict, split: dict) -> datetime:
    """Find the latest frozen selection target without inspecting final metadata."""
    return _target_end(specification, split, "selection")


def _target_end(specification: dict, split: dict, partition: str) -> datetime:
    ends = []
    for name, dataset in split["datasets"].items():
        config = specification["datasets"][name]
        for series in dataset["series"].values():
            origins = series["origins"][partition]
            if origins:
                origin = datetime.fromisoformat(origins[-1]).astimezone(UTC)
                ends.append(
                    origin + frequency_step(config["frequency"]) * series["horizon"]
                )
    if not ends:
        raise ValueError(f"phase1b split has no {partition} target windows")
    return max(ends)
