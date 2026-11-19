"""Shared, development-only rule for choosing among pipeline candidates.

The product provider and the benchmark both call this rule, so the benchmark
measures the decision the product makes.

Candidates have a complexity level: 1 single models, 2 ensembles and covariate
variants, 3 full pipelines. The lowest-MAE level-1 candidate is the incumbent. A
candidate of a higher level replaces the incumbent only when the paired block
bootstrap over exploration origins gives a 95% lower bound above zero for the
relative MASE improvement, and, when both have quantiles, its CRPS is at most
0.5% worse. The CRPS compared is the raw development CRPS of every candidate, so
calibration cannot favour one candidate over another. With fewer than
MIN_DEVELOPMENT_ORIGINS origins, only level 1 is used.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from ..evaluation.paired_bootstrap import BOOTSTRAP_SAMPLES, block_bootstrap

MIN_DEVELOPMENT_ORIGINS = 8
CRPS_TOLERANCE = 0.005
SELECTION_SEED = 20261119
LossKey = tuple[str, str]


@dataclass(frozen=True)
class CandidateScore:
    """Development losses for one candidate, keyed by (series, origin)."""

    name: str
    level: int
    losses: Mapping[LossKey, float]
    crps: float | None = None

    @property
    def mae(self) -> float | None:
        if not self.losses:
            return None
        return sum(self.losses.values()) / len(self.losses)


@dataclass(frozen=True)
class Challenge:
    """Outcome of one higher-level candidate tested against the incumbent."""

    name: str
    level: int
    lower: float | None
    crps_ok: bool
    replaced: bool
    reason: str


@dataclass(frozen=True)
class SelectionDecision:
    chosen: CandidateScore
    origins: int
    challenges: tuple[Challenge, ...]
    reason: str


def _mae(candidate: CandidateScore) -> float:
    value = candidate.mae
    return float("inf") if value is None else value


def _origins(candidates: Sequence[CandidateScore]) -> int:
    return len({origin for item in candidates for _, origin in item.losses})


def _paired(
    challenger: CandidateScore, incumbent: CandidateScore
) -> dict[str, list[tuple[str, float, float]]]:
    paired: dict[str, list[tuple[str, float, float]]] = {}
    for (series, origin), loss in challenger.losses.items():
        reference = incumbent.losses.get((series, origin))
        if reference is not None:
            paired.setdefault(series, []).append((origin, loss, reference))
    for values in paired.values():
        values.sort(key=lambda item: item[0])
    return paired


def _challenge(
    challenger: CandidateScore,
    incumbent: CandidateScore,
    *,
    horizon: int,
    stride: int,
) -> Challenge:
    paired = _paired(challenger, incumbent)
    lower = None
    if paired:
        result = block_bootstrap(
            paired,
            horizon=horizon,
            stride=stride,
            seed=SELECTION_SEED,
            samples=BOOTSTRAP_SAMPLES,
        )
        lower = result["relative_skill_lower"]
    crps_ok = True
    if challenger.crps is not None and incumbent.crps is not None:
        crps_ok = challenger.crps <= incumbent.crps * (1.0 + CRPS_TOLERANCE)
    if lower is None or lower <= 0:
        reason = "bootstrap_lower_not_above_zero"
    elif not crps_ok:
        reason = "crps_worse_than_tolerance"
    else:
        reason = "significant_improvement"
    return Challenge(
        name=challenger.name,
        level=challenger.level,
        lower=lower,
        crps_ok=crps_ok,
        replaced=reason == "significant_improvement",
        reason=reason,
    )


def choose_candidate(
    candidates: Sequence[CandidateScore], *, horizon: int, stride: int
) -> SelectionDecision | None:
    """Return the chosen candidate and the test record; None when nothing is scored."""
    indexed = [(index, item) for index, item in enumerate(candidates) if item.losses]
    if not indexed:
        return None
    base_level = min(item.level for _, item in indexed)
    base = [(index, item) for index, item in indexed if item.level == base_level]
    _, incumbent = min(base, key=lambda pair: (_mae(pair[1]), pair[0]))
    origins = _origins([item for _, item in indexed])
    if origins < MIN_DEVELOPMENT_ORIGINS:
        return SelectionDecision(incumbent, origins, (), "fewer_than_8_origins")
    higher = sorted(
        ((index, item) for index, item in indexed if item.level > base_level),
        key=lambda pair: (pair[1].level, _mae(pair[1]), pair[0]),
    )
    challenges = []
    for _, challenger in higher:
        outcome = _challenge(challenger, incumbent, horizon=horizon, stride=stride)
        challenges.append(outcome)
        if outcome.replaced:
            incumbent = challenger
    reason = (
        "replaced_by_significant_candidate"
        if incumbent.level > base_level
        else "simplest_level_kept"
    )
    return SelectionDecision(incumbent, origins, tuple(challenges), reason)
