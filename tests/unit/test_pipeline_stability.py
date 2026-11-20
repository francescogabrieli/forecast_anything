from datetime import UTC, datetime, timedelta

from forecast_anything.evaluation.selection_stability import (
    origin_blocks,
    reliability_from_assumptions,
    reliability_level,
)
from forecast_anything.providers.pipeline_selection import (
    RECENT_LOWER_FLOOR,
    CandidateScore,
    choose_candidate,
)

HORIZON = 1
STRIDE = 1


def _origins(count):
    start = datetime(2010, 1, 1, tzinfo=UTC)
    return [(start + timedelta(days=day)).isoformat() for day in range(count)]


def _candidate(name, level, origins, values):
    losses = {
        ("sales", origin): value for origin, value in zip(origins, values, strict=True)
    }
    return CandidateScore(name, level, losses)


def _choose(candidates):
    return choose_candidate(candidates, horizon=HORIZON, stride=STRIDE)


def test_challenger_that_wins_on_average_but_loses_the_recent_block_is_not_chosen():
    origins = _origins(12)
    incumbent = _candidate("timestral_123m", 1, origins, [1.0] * 12)
    # Ahead on the two oldest blocks, behind on the most recent one.
    challenger = _candidate(
        "pipeline_timestral_123m", 3, origins, [0.5] * 8 + [1.3] * 4
    )

    decision = _choose([incumbent, challenger])

    assert decision.chosen.name == "timestral_123m"
    challenge = decision.challenges[0]
    assert challenge.lower > 0
    assert challenge.block_gains[-1] < 0
    assert challenge.reason == "block_improvement_not_positive"
    assert not challenge.replaced


def test_challenger_that_wins_in_every_block_is_chosen():
    origins = _origins(12)
    incumbent = _candidate("timestral_123m", 1, origins, [1.0] * 12)
    stable = _candidate("pipeline_timestral_123m", 3, origins, [0.95] * 12)

    decision = _choose([incumbent, stable])

    assert decision.chosen.name == "pipeline_timestral_123m"
    challenge = decision.challenges[0]
    assert challenge.replaced
    assert challenge.reason == "significant_improvement"
    assert all(gain > 0 for gain in challenge.block_gains)
    assert challenge.recent_lower > RECENT_LOWER_FLOOR


def test_fewer_than_four_origins_per_block_keeps_the_level_one_model():
    origins = _origins(11)
    incumbent = _candidate("timestral_123m", 1, origins, [1.0] * 11)
    stable = _candidate("pipeline_timestral_123m", 3, origins, [0.95] * 11)

    decision = _choose([incumbent, stable])

    assert decision.chosen.name == "timestral_123m"
    assert decision.reason == "fewer_than_4_origins_per_block"
    assert decision.challenges == ()


def test_origin_blocks_are_consecutive_and_differ_by_at_most_one_origin():
    origins = _origins(13)

    blocks = origin_blocks(origins)

    assert [sorted(block) for block in blocks] == [
        origins[0:5],
        origins[5:9],
        origins[9:13],
    ]


def test_reliability_is_high_when_the_choice_wins_every_block_with_margin():
    origins = _origins(12)
    incumbent = _candidate("timestral_123m", 1, origins, [1.0] * 12)
    stable = _candidate("pipeline_timestral_123m", 3, origins, [0.95] * 12)

    decision = _choose([incumbent, stable])

    assert decision.reliability == "high"
    assert decision.reliability_reason == "all_blocks_won_and_margin_significant"
    assert decision.blocks_won == 3
    assert decision.runner_up == "timestral_123m"
    assert decision.margin_lower > 0


def test_reliability_is_media_when_the_choice_wins_only_some_blocks():
    origins = _origins(12)
    incumbent = _candidate("timestral_123m", 1, origins, [1.0] * 12)
    other = _candidate("pipeline_timestral_123m", 3, origins, [0.5] * 8 + [1.3] * 4)

    decision = _choose([incumbent, other])

    assert decision.chosen.name == "timestral_123m"
    assert decision.blocks_won == 1
    assert decision.reliability == "medium"


def test_reliability_is_low_with_fewer_than_eight_development_origins():
    origins = _origins(7)
    incumbent = _candidate("timestral_123m", 1, origins, [1.0] * 7)
    stable = _candidate("pipeline_timestral_123m", 3, origins, [0.95] * 7)

    decision = _choose([incumbent, stable])

    assert decision.reliability == "low"
    assert decision.reliability_reason == "fewer_than_8_origins"


def test_single_candidate_keeps_its_choice_and_is_rated_low():
    origins = _origins(12)
    only = _candidate("timestral_123m", 1, origins, [1.0] * 12)

    decision = _choose([only])

    assert decision.chosen.name == "timestral_123m"
    assert decision.reason == "simplest_level_kept"
    assert decision.reliability == "low"
    assert decision.reliability_reason == "no_alternative_candidate"


def test_identical_development_losses_give_identical_decisions():
    origins = _origins(12)
    incumbent = _candidate("timestral_123m", 1, origins, [1.0] * 12)
    stable = _candidate("pipeline_timestral_123m", 3, origins, [0.95] * 12)

    assert _choose([incumbent, stable]) == _choose([incumbent, stable])


def test_reliability_level_table_covers_each_label():
    assert reliability_level(
        origins=7, blocks=3, blocks_won=3, has_runner_up=True, margin_lower=0.1
    ) == ("low", "fewer_than_8_origins")
    assert reliability_level(
        origins=12, blocks=3, blocks_won=0, has_runner_up=True, margin_lower=0.1
    ) == ("low", "no_block_won")
    assert (
        reliability_level(
            origins=12, blocks=3, blocks_won=3, has_runner_up=True, margin_lower=0.1
        )[0]
        == "high"
    )
    assert (
        reliability_level(
            origins=10, blocks=3, blocks_won=3, has_runner_up=True, margin_lower=0.1
        )[0]
        == "medium"
    )
    assert (
        reliability_level(
            origins=12, blocks=3, blocks_won=3, has_runner_up=True, margin_lower=-0.1
        )[0]
        == "medium"
    )


def test_reliability_label_is_read_back_from_the_decision_record_only():
    record = (
        "pipeline_auto_selection=timestral_123m; level=1; "
        "selection_reliability=medium; selection_reliability_reason=partial"
    )

    assert reliability_from_assumptions(["synthetic fixture", record]) == "medium"
    assert reliability_from_assumptions(["synthetic fixture"]) is None
    unknown = "pipeline_auto_selection=x; selection_reliability=certa"
    assert reliability_from_assumptions([unknown]) is None
