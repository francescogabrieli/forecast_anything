"""Phase 7b historical origins: enumeration, validity and model requests (no model call).

For each primary dataset and calendar group, origins follow the manifest selection
stride, starting at the first index with min_history observations. An origin is kept
only when its horizon targets end at or before the group's selection end, so no target
falls in the final partition. Series validity uses the phase 1c rule (complete history,
no missing target), and the request is built with the phase 1c helpers so that the
Timestral configuration is the same as in phase 5.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime

from .phase1b_data import ForecastJob, _calendar_groups, _valid_panel, request_for
from .phase1b_runner import _member_request

PRIMARY_DATASETS = (
    "m5_hierarchy",
    "m4_daily",
    "energy_active",
    "energy_reactive",
    "wikipedia",
)
MODEL = "timestral_123m"
PARTITION = "historical"


@dataclass(frozen=True)
class HistoricalOrigin:
    dataset: str
    domain: str
    origin: datetime
    series_ids: tuple[str, ...]
    selection_end: datetime
    job: ForecastJob

    @property
    def key(self) -> str:
        return f"{self.dataset}|{self.origin.isoformat()}|{'|'.join(self.series_ids)}"


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value)


def enumerate_origins(specification, datasets, split) -> list[HistoricalOrigin]:
    """All historical origin calls of the primary datasets, in chronological order."""
    calls: list[HistoricalOrigin] = []
    for name in PRIMARY_DATASETS:
        config = specification["datasets"][name]
        horizon = config["horizon"]
        minimum = config.get("min_history", 1)
        stride = config["selection_stride"]
        for group in _calendar_groups(datasets[name]):
            boundaries = {
                panel.series_id: _parse(
                    split["datasets"][name]["series"][panel.series_id]["boundaries"][
                        "selection_end"
                    ]
                )
                for panel in group
            }
            selection_end = min(boundaries.values())
            timestamps = group[0].timestamps
            index = minimum - 1
            while index + horizon < len(timestamps):
                origin = timestamps[index]
                last_target = timestamps[index + horizon]
                if last_target > selection_end:
                    break
                valid = tuple(
                    panel
                    for panel in group
                    if _valid_panel(panel, origin, horizon, minimum)
                )
                if valid:
                    units = {panel.unit for panel in valid}
                    if len(units) != 1:
                        raise ValueError(f"incompatible units in {name}")
                    job = ForecastJob(
                        name,
                        config["domain"],
                        PARTITION,
                        origin,
                        valid,
                        horizon,
                        config["period"],
                        config["frequency"],
                        units.pop(),
                    )
                    calls.append(
                        HistoricalOrigin(
                            dataset=name,
                            domain=config["domain"],
                            origin=origin,
                            series_ids=tuple(panel.series_id for panel in valid),
                            selection_end=selection_end,
                            job=job,
                        )
                    )
                index += stride
    return calls


def model_request(call: HistoricalOrigin, m5_context=None):
    """The Timestral member request, identical to the phase 1c construction.

    M5 origins carry the calendar, SNAP and price covariates of the cov_v1 member through
    the same M5FeatureContext used by phase 1c; every other dataset has no known future.
    """
    known = (
        m5_context.known_future(call.job) if call.dataset == "m5_hierarchy" else None
    )
    request = request_for(call.job, known)
    return _member_request(MODEL, request, call.job.period, known)


def calls_digest(calls: list[HistoricalOrigin]) -> str:
    keys = [call.key for call in calls]
    return hashlib.sha256(json.dumps(keys, sort_keys=True).encode()).hexdigest()
