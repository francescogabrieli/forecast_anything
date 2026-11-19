from forecast_anything.providers.pipeline_selection import (
    MIN_DEVELOPMENT_ORIGINS,
    CandidateScore,
    choose_candidate,
)

HORIZON = 1
STRIDE = 1
ORIGINS = [f"2010-01-{day:02d}T00:00:00+00:00" for day in range(1, 21)]


def _losses(values, series="sales"):
    return {
        (series, origin): value for origin, value in zip(ORIGINS, values, strict=True)
    }


def _candidate(name, level, values, crps=None):
    return CandidateScore(name, level, _losses(values), crps)


def test_noisy_two_percent_gain_does_not_replace_the_simple_model():
    incumbent = _candidate("timestral_28m", 1, [1.0] * 20)
    # Same mean loss as a 2% gain, but the gain flips sign across origins.
    noisy = _candidate("ensemble_timestral_pair", 2, [0.5, 1.46] * 10)

    decision = choose_candidate([incumbent, noisy], horizon=HORIZON, stride=STRIDE)

    assert decision.chosen.name == "timestral_28m"
    challenge = decision.challenges[0]
    assert challenge.lower is None or challenge.lower <= 0
    assert challenge.reason == "bootstrap_lower_not_above_zero"
    assert not challenge.replaced


def test_stable_improvement_on_every_origin_replaces_the_simple_model():
    incumbent = _candidate("timestral_28m", 1, [1.0] * 20)
    stable = _candidate("ensemble_timestral_pair", 2, [0.95] * 20)

    decision = choose_candidate([incumbent, stable], horizon=HORIZON, stride=STRIDE)

    assert decision.chosen.name == "ensemble_timestral_pair"
    assert decision.challenges[0].replaced
    assert decision.challenges[0].lower > 0


def test_fewer_than_eight_development_origins_keep_the_best_level_one_model():
    assert MIN_DEVELOPMENT_ORIGINS == 8
    short = [1.0] * 7
    incumbent = CandidateScore(
        "timestral_28m",
        1,
        {
            ("sales", origin): value
            for origin, value in zip(ORIGINS[:7], short, strict=True)
        },
    )
    stable = CandidateScore(
        "ensemble_timestral_pair",
        2,
        {("sales", origin): 0.5 for origin in ORIGINS[:7]},
    )

    decision = choose_candidate([incumbent, stable], horizon=HORIZON, stride=STRIDE)

    assert decision.chosen.name == "timestral_28m"
    assert decision.reason == "fewer_than_8_origins"
    assert decision.challenges == ()


def test_between_28m_and_123m_the_lower_mae_wins_even_when_close():
    member_28m = _candidate("timestral_28m", 1, [1.000] * 20)
    member_123m = _candidate("timestral_123m", 1, [0.999] * 20)

    decision = choose_candidate(
        [member_28m, member_123m], horizon=HORIZON, stride=STRIDE
    )

    assert decision.chosen.name == "timestral_123m"
    assert decision.challenges == ()


def test_crps_worse_than_half_a_percent_blocks_a_significant_mae_gain():
    incumbent = _candidate("timestral_28m", 1, [1.0] * 20, crps=1.0)
    challenger = _candidate("timestral_28m_cov_v2", 2, [0.9] * 20, crps=1.01)

    decision = choose_candidate([incumbent, challenger], horizon=HORIZON, stride=STRIDE)

    assert decision.chosen.name == "timestral_28m"
    assert decision.challenges[0].reason == "crps_worse_than_tolerance"


def test_crps_within_half_a_percent_allows_the_significant_mae_gain():
    incumbent = _candidate("timestral_28m", 1, [1.0] * 20, crps=1.0)
    challenger = _candidate("timestral_28m_cov_v2", 2, [0.9] * 20, crps=1.004)

    decision = choose_candidate([incumbent, challenger], horizon=HORIZON, stride=STRIDE)

    assert decision.chosen.name == "timestral_28m_cov_v2"


def test_higher_level_candidates_are_never_chosen_without_a_significant_gain():
    incumbent = _candidate("timestral_28m", 1, [1.0] * 20)
    same = _candidate("pipeline_timestral_28m", 3, [1.0] * 20)

    decision = choose_candidate([incumbent, same], horizon=HORIZON, stride=STRIDE)

    assert decision.chosen.name == "timestral_28m"
    assert decision.reason == "simplest_level_kept"


def test_candidates_without_losses_are_ignored_and_none_means_no_evidence():
    empty = CandidateScore("timestral_123m", 1, {})

    assert choose_candidate([empty], horizon=HORIZON, stride=STRIDE) is None
