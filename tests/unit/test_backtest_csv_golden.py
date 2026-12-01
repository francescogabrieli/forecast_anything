"""CSV backtests keep the outputs of the committed release, checked by digest."""

import hashlib
import json
from datetime import UTC, datetime, timedelta

import pytest

from forecast_anything.backtesting.planning import prepare_backtest
from forecast_anything.backtesting.runner import execute_backtest
from forecast_anything.backtesting.store import BacktestStore
from forecast_anything.contracts import (
    BacktestSettings,
    ForecastSelection,
    Observation,
    SourceSpec,
)
from forecast_anything.providers.baseline import SeasonalNaiveProvider
from forecast_anything.runtime import Runtime
from forecast_anything.sources.catalog import SourceRevision
from forecast_anything.store import Ledger

START = datetime(2026, 1, 1, tzinfo=UTC)

# SHA-256 of the canonical JSON of each scenario's plan, origins, report,
# outcomes and evaluations, as produced by the committed release (HEAD 7ff0cb4).
GOLDEN = {
    "boundary_delay_excluded": "fc71d2ecdad0bea9e9b3c592f15a99efa73df23b01bd4b7196221cf9f8070052",
    "gap_missing": "e54036f6cbfcf48b0ea702690fcb804076536db72c949e04063e693a24a34d91",
    "long_week_h3": "f92a8259aca361bcc0f4fdba3519c3169a5fe989d8bb8888ad6695b3d3724f1a",
    "offset_hour": "ceb2cca5340df07199fc705770d47ef8a2c56a92671448c49915c39b3165a25f",
    "plain_h2": "ba8dfcd98fafa9455071b30f742cb330a67aa7c8574affdf753b6a8db4a1a907",
    "requalify_floor": "661070a10afbf5fe90e76a56012c2402d218e031a5d584c2c76727f943a13a46",
    "revision_late": "a3bd654af74abea1bbf50c557c4ec57ac7e00f24f20941f28c8893c4035c9e0d",
    "two_day_delay_excluded": "e4867b1e9678b8664b63fa16dec52367b6640751d3a4c823b924fa75cc73f1f4",
}


def rows(count, *, delay=timedelta(0), drop=(), revised=None):
    out = [
        Observation(
            series_id="sales",
            event_time=START + timedelta(days=index),
            available_at=START + timedelta(days=index) + delay,
            revision="a",
            value=float((index * 7) % 11 + index // 3),
            unit="count",
        )
        for index in range(count)
        if index not in drop
    ]
    if revised is not None:
        index, value = revised
        out.append(
            Observation(
                series_id="sales",
                event_time=START + timedelta(days=index),
                available_at=START + timedelta(days=index + 3),
                revision="b",
                value=value,
                unit="count",
            )
        )
    return tuple(out)


def csv_revision():
    return SourceRevision(
        revision="revision-1",
        assumptions=(),
        spec=SourceSpec(
            source_id="sales",
            kind="csv",
            location="/not/read.csv",
            refresh_seconds=60,
            mapping={
                "frequency": {"constant": "1d"},
                "timezone": {"constant": "UTC"},
                "calendar": {"constant": "gregorian"},
            },
        ),
    )


SCENARIOS = {
    "plain_h2": dict(observations=rows(16), horizon=2, period=2, captured=15),
    "offset_hour": dict(
        observations=rows(16, delay=timedelta(hours=1)),
        horizon=2,
        period=2,
        captured=16,
        settings=BacktestSettings(origin_offset_seconds=3600),
    ),
    "boundary_delay_excluded": dict(
        observations=rows(16, delay=timedelta(days=1)),
        horizon=2,
        period=2,
        captured=18,
    ),
    "two_day_delay_excluded": dict(
        observations=rows(16, delay=timedelta(days=2)),
        horizon=2,
        period=2,
        captured=18,
    ),
    "gap_missing": dict(
        observations=rows(20, drop=(7,)), horizon=3, period=3, captured=19
    ),
    "long_week_h3": dict(
        observations=rows(60),
        horizon=3,
        period=7,
        captured=55,
        settings=BacktestSettings(max_origins_per_partition=12),
    ),
    "requalify_floor": dict(
        observations=rows(60),
        horizon=3,
        period=7,
        captured=55,
        origin_target_after=START + timedelta(days=40),
    ),
    "revision_late": dict(
        observations=rows(30, revised=(10, 99.0)),
        horizon=2,
        period=2,
        captured=28,
    ),
}


def all_outcomes(store, backtest_id):
    outcomes, offset = [], 0
    while True:
        page = store.list_origins(backtest_id, offset=offset, limit=50)
        outcomes.extend(page.origins)
        if page.next_offset is None:
            return outcomes
        offset = page.next_offset


def run_scenario(name, scenario, tmp_path):
    ledger = Ledger(tmp_path / f"{name}.db")
    runtime = Runtime(
        ledger,
        {"seasonal_naive": SeasonalNaiveProvider(99)},
        {},
        lambda: START + timedelta(days=80),
    )
    store = BacktestStore(ledger)
    plan = prepare_backtest(
        f"parity-{name}",
        csv_revision(),
        scenario["observations"],
        ForecastSelection(
            provider="seasonal_naive",
            horizon=scenario["horizon"],
            options={"period": scenario["period"]},
        ),
        scenario.get("settings", BacktestSettings()),
        START + timedelta(days=scenario["captured"]),
        provider_contracts={"seasonal_naive": SeasonalNaiveProvider(9).capabilities()},
        origin_target_after=scenario.get("origin_target_after"),
    )
    report = execute_backtest(runtime, store, plan, lease_guard=None)
    outcomes = all_outcomes(store, plan.backtest_id)
    evaluations = {
        item.evaluation_id: ledger.get_evaluation(item.evaluation_id).model_dump(
            mode="json"
        )
        for item in outcomes
        if item.evaluation_id is not None
    }
    return {
        "plan_id": plan.plan_id,
        "plan_assumptions": list(plan.assumptions),
        "origins": [item.model_dump(mode="json") for item in plan.origins],
        "report": report.model_dump(mode="json"),
        "outcomes": [item.model_dump(mode="json") for item in outcomes],
        "evaluations": evaluations,
    }


def digest(payload):
    canonical = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def test_every_csv_scenario_has_a_golden_digest():
    assert set(GOLDEN) == set(SCENARIOS)


@pytest.mark.parametrize("name", sorted(SCENARIOS))
def test_csv_backtest_outputs_match_the_committed_release(name, tmp_path):
    payload = run_scenario(name, SCENARIOS[name], tmp_path)
    assert digest(payload) == GOLDEN[name]
