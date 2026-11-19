"""Declared, replay-verified equivalence for one source hash in the phase 4 identity.

phase4-r1 recorded src/forecast_anything/providers/classical_statsforecast.py at
commit 8fb8a61 (SHA-256 9a528d73...). HEAD (4c9a26b) differs from that version only
by a type-only annotation (`truncate: Any`, same value), introduced by the mypy
fixes 2b1e06f and 6882281. This module accepts exactly that pair of hashes, and only
after an exact replay of classical forecasts on HEAD reproduces the recorded points
and quantiles bit for bit. Any other hash difference keeps blocking the reuse.
"""

from __future__ import annotations

import hashlib
import json
import random
from dataclasses import asdict, dataclass

from .phase1b_data import request_for
from .phase1b_runner import _member_request
from .phase4_checkpoint import _differences

REPLAY_SEED = 20261119
REPLAY_JOBS_PER_DOMAIN = 6
CLASSICAL_MODELS = ("ets", "theta", "autoarima")
PRIMARY_DATASETS = {
    "retail": ("m5_hierarchy",),
    "energy": ("energy_active", "energy_reactive"),
    "macro": ("m4_daily",),
    "web_traffic": ("wikipedia",),
}


@dataclass(frozen=True)
class DeclaredEquivalence:
    path: str
    recorded_sha256: str
    current_sha256: str
    recorded_commit: str
    current_commit: str
    reason: str


CLASSICAL_STATSFORECAST = DeclaredEquivalence(
    path="src/forecast_anything/providers/classical_statsforecast.py",
    recorded_sha256="9a528d73c2be042e6f6e4cfda573da22b46cdf93358a83ff4da44ed73a38c2d3",
    current_sha256="bf6f62846457aac3dfc2a198ea84e917beeb8719aff25755638f917887763fc9",
    recorded_commit="8fb8a61",
    current_commit="6882281",
    reason="type-only mypy fix",
)
DECLARED_EQUIVALENCES = (CLASSICAL_STATSFORECAST,)


def _canonical(value) -> str:
    return json.dumps(value, sort_keys=True, allow_nan=False)


def _digest(value) -> str:
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def classify_differences(recorded: dict, current: dict) -> tuple[list[str], list[str]]:
    """Split identity differences into declared equivalences and blocking differences.

    A difference is accepted only when it is the exact declared pair of hashes for a
    declared path. Every other difference blocks the reuse.
    """
    accepted, blocking = [], []
    recorded_hashes = recorded.get("source_sha256", {})
    current_hashes = current.get("source_sha256", {})
    for path in _differences(recorded, current):
        matched = False
        for equivalence in DECLARED_EQUIVALENCES:
            if path != f".source_sha256.{equivalence.path}":
                continue
            matched = (
                recorded_hashes.get(equivalence.path) == equivalence.recorded_sha256
                and current_hashes.get(equivalence.path) == equivalence.current_sha256
            )
        (accepted if matched else blocking).append(path)
    return accepted, blocking


def equivalence_record() -> list[dict]:
    return [asdict(item) for item in DECLARED_EQUIVALENCES]


def select_replay_jobs(keys, jobs) -> list[tuple[str, str, object, tuple[str, ...]]]:
    """Deterministic sample: 6 jobs per primary domain, all jobs with period > 24."""
    rng = random.Random(REPLAY_SEED)
    chosen = []
    for domain, datasets in PRIMARY_DATASETS.items():
        pool = sorted(
            (key, job)
            for key, job in zip(keys, jobs, strict=True)
            if job.dataset in datasets
        )
        for key, job in rng.sample(pool, min(REPLAY_JOBS_PER_DOMAIN, len(pool))):
            chosen.append((domain, key, job, CLASSICAL_MODELS))
    long_season = sorted(
        (key, job) for key, job in zip(keys, jobs, strict=True) if job.period > 24
    )
    for key, job in long_season:
        chosen.append(("long_season", key, job, ("autoarima",)))
    return chosen


def verify_equivalence_replay(keys, jobs, source_records, providers) -> dict:
    """Recompute the sample on HEAD and require bit-identical points and quantiles."""
    selected = select_replay_jobs(keys, jobs)
    recorded_rows, replayed_rows = [], []
    per_domain: dict[str, int] = {}
    long_season_jobs = set()
    for domain, key, job, names in selected:
        request = request_for(job, None)
        record = source_records[key]
        for name in names:
            member_request = _member_request(name, request, job.period, None)
            replayed = providers[name].forecast(member_request).model_dump(mode="json")
            recorded = record["artifact"]["forecasts"][name]
            for field in ("point", "quantiles"):
                if _canonical(replayed.get(field)) != _canonical(recorded.get(field)):
                    raise ValueError(
                        f"equivalence replay mismatch: {name} {field} "
                        f"{job.dataset} {job.origin.isoformat()} key={key}"
                    )
            recorded_rows.append(
                {
                    "job_key": key,
                    "provider": name,
                    "point": recorded["point"],
                    "quantiles": recorded.get("quantiles"),
                }
            )
            replayed_rows.append(
                {
                    "job_key": key,
                    "provider": name,
                    "point": replayed["point"],
                    "quantiles": replayed.get("quantiles"),
                }
            )
            per_domain[domain] = per_domain.get(domain, 0) + 1
            if domain == "long_season":
                long_season_jobs.add(key)
    recorded_digest = _digest(recorded_rows)
    replayed_digest = _digest(replayed_rows)
    if recorded_digest != replayed_digest:
        raise ValueError("equivalence replay digests differ")
    return {
        "identical": True,
        "comparisons": len(replayed_rows),
        "jobs": len({key for _, key, _, _ in selected}),
        "comparisons_per_domain": per_domain,
        "long_season_jobs": len(long_season_jobs),
        "results_sha256_recorded": recorded_digest,
        "results_sha256_replayed": replayed_digest,
    }
