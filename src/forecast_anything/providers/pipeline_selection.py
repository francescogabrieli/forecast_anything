"""Shared, development-only rule for choosing among pipeline candidates.

The product provider and the Phase 4 benchmark both call this rule so that the
benchmark measures the same decision the product makes.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

# Ordered from simplest to most complex. Ties and differences below the
# tolerance keep the simpler candidate.
CANDIDATE_ORDER = (
    "timestral_28m",
    "timestral_123m",
    "ensemble_timestral_pair",
    "pipeline_timestral_28m",
    "pipeline_timestral_123m",
)
PARITY_TOLERANCE = 0.005


@dataclass(frozen=True)
class CandidateScore:
    """Development scores for one candidate; crps is None for point-only candidates."""

    name: str
    mae: float | None
    crps: float | None = None


def _clearly_better(challenger: CandidateScore, incumbent: CandidateScore) -> bool:
    if challenger.mae is None or incumbent.mae is None:
        raise TypeError("candidate comparison requires development MAE")
    if challenger.mae >= incumbent.mae * (1.0 - PARITY_TOLERANCE):
        return False
    if challenger.crps is not None and incumbent.crps is not None:
        return challenger.crps < incumbent.crps * (1.0 - PARITY_TOLERANCE)
    return True


def choose_candidate(candidates: Sequence[CandidateScore]) -> CandidateScore | None:
    """Return the simplest candidate unless a more complex one clearly improves it.

    A challenger replaces the incumbent only when its scaled MAE is at least
    0.5% lower and, if both have quantiles, its CRPS is at least 0.5% lower.
    Candidates without a MAE are ignored; None means there was no evidence.
    """
    eligible = sorted(
        (candidate for candidate in candidates if candidate.mae is not None),
        key=lambda candidate: CANDIDATE_ORDER.index(candidate.name),
    )
    if not eligible:
        return None
    incumbent = eligible[0]
    for challenger in eligible[1:]:
        if _clearly_better(challenger, incumbent):
            incumbent = challenger
    return incumbent
