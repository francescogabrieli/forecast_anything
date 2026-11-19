import pytest

from forecast_anything.providers.pipeline_selection import (
    CANDIDATE_ORDER,
    PARITY_TOLERANCE,
    CandidateScore,
    choose_candidate,
)


def test_choose_candidate_keeps_simplest_when_differences_are_under_half_percent():
    candidates = [
        CandidateScore("timestral_28m", 1.000),
        CandidateScore("timestral_123m", 0.996),
        CandidateScore("pipeline_timestral_123m", 0.9955),
    ]

    chosen = choose_candidate(candidates)

    assert chosen is not None
    assert chosen.name == "timestral_28m"


def test_choose_candidate_switches_when_mae_improves_by_more_than_tolerance():
    candidates = [
        CandidateScore("timestral_28m", 1.000),
        CandidateScore("timestral_123m", 0.9900),
    ]

    chosen = choose_candidate(candidates)

    assert chosen is not None
    assert chosen.name == "timestral_123m"


def test_choose_candidate_requires_crps_improvement_when_both_have_quantiles():
    better_mae_worse_crps = [
        CandidateScore("timestral_28m", 1.000, crps=0.50),
        CandidateScore("timestral_123m", 0.900, crps=0.60),
    ]
    better_mae_and_crps = [
        CandidateScore("timestral_28m", 1.000, crps=0.50),
        CandidateScore("timestral_123m", 0.900, crps=0.40),
    ]

    assert choose_candidate(better_mae_worse_crps).name == "timestral_28m"
    assert choose_candidate(better_mae_and_crps).name == "timestral_123m"


def test_choose_candidate_ignores_candidates_without_development_mae():
    candidates = [
        CandidateScore("timestral_28m", None),
        CandidateScore("pipeline_timestral_28m", 0.8),
    ]

    chosen = choose_candidate(candidates)

    assert chosen is not None
    assert chosen.name == "pipeline_timestral_28m"


def test_choose_candidate_returns_none_without_evidence():
    assert choose_candidate([CandidateScore("timestral_28m", None)]) is None
    assert choose_candidate([]) is None


def test_candidate_order_is_simplest_first_and_tolerance_is_half_percent():
    assert CANDIDATE_ORDER == (
        "timestral_28m",
        "timestral_123m",
        "ensemble_timestral_pair",
        "pipeline_timestral_28m",
        "pipeline_timestral_123m",
    )
    assert pytest.approx(0.005) == PARITY_TOLERANCE
