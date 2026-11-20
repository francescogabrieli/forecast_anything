"""Time blocks and the development reliability label for pipeline choices.

The helpers take plain origin keys and counts, so the product rule, the benchmark
and the result presentation share one definition. The presentation reads the label
back from the decision record in the forecast assumptions.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Literal, cast

STABILITY_BLOCKS = 3
MIN_BLOCK_ORIGINS = 4
MIN_DEVELOPMENT_ORIGINS = 8
ReliabilityLevel = Literal["high", "medium", "low"]
RELIABILITY_LEVELS: tuple[str, ...] = ("high", "medium", "low")
RELIABILITY_KEY = "selection_reliability"
DECISION_PREFIX = "pipeline_auto_selection="


def origin_blocks(
    origins: Sequence[str], count: int = STABILITY_BLOCKS
) -> tuple[frozenset[str], ...]:
    """Split chronologically sorted origins into consecutive blocks.

    Block sizes differ by at most one origin; earlier blocks take the extra origin.
    """
    base, extra = divmod(len(origins), count)
    blocks: list[frozenset[str]] = []
    start = 0
    for index in range(count):
        size = base + (1 if index < extra else 0)
        blocks.append(frozenset(origins[start : start + size]))
        start += size
    return tuple(blocks)


def reliability_level(
    *,
    origins: int,
    blocks: int,
    blocks_won: int,
    has_runner_up: bool,
    margin_lower: float | None,
) -> tuple[str, str]:
    """Return (level, reason) from development evidence only.

    `low`: too few origins, nothing to compare with, or no block won.
    `high`: every block is won, there are enough origins for full blocks, and the
    bootstrap lower bound against the runner-up is above zero.
    `medium`: any other case.
    """
    if origins < MIN_DEVELOPMENT_ORIGINS:
        return "low", "fewer_than_8_origins"
    if not has_runner_up:
        return "low", "no_alternative_candidate"
    if blocks_won == 0:
        return "low", "no_block_won"
    full_blocks = origins >= blocks * MIN_BLOCK_ORIGINS
    if (
        full_blocks
        and blocks_won == blocks
        and margin_lower is not None
        and margin_lower > 0
    ):
        return "high", "all_blocks_won_and_margin_significant"
    return "medium", "partial_consistency_or_margin_not_significant"


def reliability_from_assumptions(assumptions: Iterable[str]) -> ReliabilityLevel | None:
    """Read the reliability label from the pipeline_auto decision record, if any."""
    for text in assumptions:
        if not text.startswith(DECISION_PREFIX):
            continue
        for part in text.split("; "):
            key, _, value = part.partition("=")
            if key == RELIABILITY_KEY and value in RELIABILITY_LEVELS:
                return cast("ReliabilityLevel", value)
    return None
