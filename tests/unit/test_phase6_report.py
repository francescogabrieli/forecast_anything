import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchmarks.phase6_report import (
    MASE_LIMIT,
    PRIMARY_DOMAINS,
    best_single,
    comparisons,
    criterion_v1,
    phase6_report,
)

DOMAINS = (
    ("retail", 28),
    ("energy", 24),
    ("macro", 14),
    ("web_traffic", 7),
)


def _summary(auto_mase_by_domain, *, auto_crps=1.02, single_crps=1.0):
    summary = {}
    for domain, horizon in DOMAINS:
        summary[(domain, horizon, "timestral_28m")] = {"mase": 1.0, "crps": single_crps}
        summary[(domain, horizon, "timestral_123m")] = {
            "mase": 0.9,
            "crps": single_crps,
        }
        summary[(domain, horizon, "pipeline_auto")] = {
            "mase": auto_mase_by_domain[domain],
            "crps": auto_crps,
        }
    return summary


def _origin_row(split, provider, origin, series_id, value, domain="macro"):
    return {
        "dataset": "synthetic",
        "domain": domain,
        "horizon": 14,
        "origin": origin,
        "provider": provider,
        "scores": {"mase": value},
        "series_id": series_id,
        "split": split,
        "stride": 1,
    }


def test_best_single_is_the_member_with_lower_validation_mase():
    summary = _summary({domain: 0.9 for domain, _ in DOMAINS})

    assert best_single(summary, "macro", 14) == "timestral_123m"


def test_criterion_v1_passes_when_every_primary_domain_is_within_limits():
    summary = _summary({domain: 0.905 for domain, _ in DOMAINS})

    criterion = criterion_v1(summary)

    assert criterion["passed"] is True
    assert criterion["domains_passed"] == sorted(PRIMARY_DOMAINS)
    assert all(row["mase_ratio"] <= MASE_LIMIT for row in criterion["domains"])


def test_criterion_v1_fails_when_one_primary_domain_exceeds_the_mase_limit():
    mases = {domain: 0.905 for domain, _ in DOMAINS}
    mases["macro"] = 0.92  # ratio above 1.01 against the 0.9 single member
    criterion = criterion_v1(_summary(mases))

    assert criterion["passed"] is False
    assert "macro" not in criterion["domains_passed"]


def test_nonzero_holdout_counts_fail_the_criterion():
    summary = _summary({domain: 0.905 for domain, _ in DOMAINS})
    final_row = _origin_row("final", "pipeline_auto", "2020-01-01", "s", 1.0)

    report = phase6_report([final_row], summary, {}, [{"split": "final"}])

    assert report["holdout_score_rows"] == 1
    assert report["holdout_forecasts"] == 1
    assert report["criterion_v1"]["passed"] is False


def test_comparisons_report_bootstrap_and_holm_fields_per_primary_domain():
    start = datetime(2020, 1, 1, tzinfo=UTC)
    origins = [(start + timedelta(days=day)).isoformat() for day in range(12)]
    rows = []
    for origin_index, origin in enumerate(origins):
        for series_id in ("a", "b"):
            base = 1.0 + 0.01 * origin_index
            rows.append(
                _origin_row("selection", "timestral_123m", origin, series_id, base)
            )
            rows.append(
                _origin_row(
                    "selection", "pipeline_auto", origin, series_id, base * 0.95
                )
            )
    summary = _summary({domain: 0.905 for domain, _ in DOMAINS})

    entries = comparisons(rows, summary)

    assert [entry["domain"] for entry in entries] == ["macro"]
    entry = entries[0]
    assert entry["reference_member"] == "timestral_123m"
    assert entry["bootstrap_relative_lower"] > 0
    assert entry["holm_adjusted_p"] is None or 0 <= entry["holm_adjusted_p"] <= 1
