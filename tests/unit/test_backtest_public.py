"""Public-series backtests: skipped periods, no look-ahead, and scored windows."""

from datetime import date, timedelta

import pytest
from backtest_fixtures import START, execute, outcomes, prepare, setup

from forecast_anything.backtesting.planning import (
    build_forecast_graph,
    prepare_backtest,
)
from forecast_anything.backtesting.scoring_window import scored_run
from forecast_anything.connectors.public import public_source_spec
from forecast_anything.contracts import (
    BacktestSettings,
    ForecastResult,
    ForecastSelection,
    Observation,
    PublicSourceRequest,
    RunRecord,
)
from forecast_anything.providers.baseline import SeasonalNaiveProvider
from forecast_anything.sources.catalog import SourceRevision
from forecast_anything.temporal import freeze

DAY = timedelta(days=1)
SERIES = "npm_downloads/react"
SELECTION = ForecastSelection(
    provider="seasonal_naive", horizon=2, options={"period": 2}
)


def public_revision():
    spec = public_source_spec(
        PublicSourceRequest(
            source_id="downloads",
            provider="npm_downloads",
            target="react",
            start=date(2026, 1, 1),
        )
    )
    return SourceRevision(revision="public-1", spec=spec, assumptions=())


def public_rows(count=40, *, late=None):
    """Daily totals published two days after their day starts, as in public.py."""
    late = late or {}
    return tuple(
        Observation(
            series_id=SERIES,
            event_time=START + DAY * index,
            available_at=START + DAY * late.get(index, index + 2),
            revision="published",
            value=10 + (index % 7) * 3 + index // 7,
            unit="downloads",
        )
        for index in range(count)
    )


def prepare_public(observations=None, *, origin_target_after=None):
    return prepare_backtest(
        "public-backtest",
        public_revision(),
        public_rows() if observations is None else observations,
        SELECTION,
        BacktestSettings(),
        START + DAY * 40,
        provider_contracts={"seasonal_naive": SeasonalNaiveProvider(9).capabilities()},
        origin_target_after=origin_target_after,
    )


def test_origins_skip_the_periods_already_started_at_issuance():
    plan = prepare_public()
    assert plan.origins
    for origin in plan.origins:
        assert origin.issuance_time == origin.nominal_origin + 2 * DAY
        assert origin.target_start == origin.nominal_origin + 3 * DAY
        assert origin.target_end == origin.nominal_origin + 4 * DAY
    assert any("start 3 steps after the origin" in text for text in plan.assumptions)


def test_csv_origins_keep_a_one_step_lead_and_no_skipping_note():
    plan = prepare()
    assert plan.origins
    for origin in plan.origins:
        assert origin.target_start == origin.nominal_origin + DAY
        assert origin.target_end == origin.nominal_origin + 2 * DAY
    assert not any("Skipped periods" in text for text in plan.assumptions)


def test_public_history_holds_only_values_published_by_issuance(tmp_path):
    plan = prepare_public()
    runtime, store, _ = setup(tmp_path, plan)
    report = execute(runtime, store, plan)
    assert report.status == "completed"
    evaluated = [o for o in outcomes(store, plan) if o.status == "evaluated"]
    assert evaluated
    for origin in evaluated:
        binding = runtime.ledger.run_bindings(origin.run_id)["downloads"]
        history = runtime.ledger.get_snapshot(binding)
        assert max(row.available_at for row in history.observations) <= (
            origin.issuance_time
        )
        assert max(row.event_time for row in history.observations) == (
            origin.nominal_origin
        )


def test_value_published_after_its_origin_excludes_only_that_origin(tmp_path):
    # Day 9 is published on day 13: origin day 10 is issued on day 12, before
    # day 9 exists for it, so the origin is excluded instead of leaking day 9.
    plan = prepare_public(public_rows(late={9: 13}))
    runtime, store, _ = setup(tmp_path, plan)
    execute(runtime, store, plan)
    by_origin = {o.nominal_origin: o for o in outcomes(store, plan)}
    excluded = by_origin[START + DAY * 10]
    # Day 9 first appears on day 13, which is the target start of origin day 10.
    assert (excluded.status, excluded.reason_code) == (
        "excluded",
        "history_published_after_target_start",
    )
    later = by_origin[START + DAY * 12]
    assert later.status == "evaluated"
    history = runtime.ledger.get_snapshot(
        runtime.ledger.run_bindings(later.run_id)["downloads"]
    )
    assert START + DAY * 9 in {row.event_time for row in history.observations}


def test_skipped_periods_are_forecast_but_not_scored(tmp_path):
    plan = prepare_public()
    runtime, store, _ = setup(tmp_path, plan)
    execute(runtime, store, plan)
    values = {row.event_time: row.value for row in public_rows()}
    origin = next(o for o in outcomes(store, plan) if o.status == "evaluated")
    stored = runtime.ledger.get_run(origin.run_id).results["model"]
    nominal = origin.nominal_origin
    assert stored.timestamps == tuple(nominal + DAY * k for k in range(1, 5))
    scored = [
        index
        for index, stamp in enumerate(stored.timestamps)
        if stamp >= origin.target_start
    ]
    assert len(scored) == 2
    expected = sum(
        abs(stored.point[0][index] - values[stored.timestamps[index]])
        for index in scored
    ) / len(scored)
    assert origin.model_mae == pytest.approx(expected)
    evaluation = runtime.ledger.get_evaluation(origin.evaluation_id)
    assert evaluation.metrics["model"]["count"] == 2


def test_gap_in_public_history_excludes_origins_that_depend_on_it(tmp_path):
    gap = START + DAY * 5
    plan = prepare_public(tuple(row for row in public_rows() if row.event_time != gap))
    runtime, store, _ = setup(tmp_path, plan)
    execute(runtime, store, plan)
    seen = outcomes(store, plan)
    assert any(o.status == "evaluated" for o in seen)
    for origin in seen:
        if origin.nominal_origin >= gap:
            # The missing day is in the history the forecast was issued from.
            assert (origin.status, origin.reason_code) == (
                "excluded",
                "missing_history",
            )
        elif origin.target_start <= gap <= origin.target_end:
            # The missing day is a scored target, so there is no actual to score.
            assert (origin.status, origin.reason_code) == (
                "insufficient_evidence",
                "incomplete_actuals",
            )
        else:
            assert origin.status == "evaluated" or (
                origin.reason_code == "insufficient_history"
            )


def test_requalification_floor_applies_to_the_first_scored_target():
    floor = START + DAY * 30
    plan = prepare_public(origin_target_after=floor)
    final = [origin for origin in plan.origins if origin.partition == "final"]
    assert final
    assert all(origin.target_start > floor for origin in final)


def test_scored_run_keeps_only_the_window_and_leaves_complete_runs_untouched():
    stamps = tuple(START + DAY * k for k in range(1, 5))
    forecast = ForecastResult(
        provider_id="controlled",
        provider_revision="1",
        series_ids=("s",),
        timestamps=stamps,
        units=("u",),
        point=((1.0, 2.0, 3.0, 4.0),),
        quantiles={
            "0.1": ((0.0, 1.0, 2.0, 3.0),),
            "0.9": ((2.0, 3.0, 4.0, 5.0),),
        },
        paths=(((1.5, 2.5, 3.5, 4.5),),),
        sample_group_id="group",
        assumptions=(),
    )
    run = RunRecord(
        run_id="run",
        graph_id="graph",
        graph_version=1,
        as_of=START,
        snapshot_ids=(),
        requested_provider={},
        actual_provider={},
        state="completed",
        results={"model": forecast},
        evidence_ids=(),
        scenario_id=None,
        parent_run_id=None,
    )
    trimmed = scored_run(run, stamps[2], stamps[3]).results["model"]
    assert trimmed.timestamps == stamps[2:]
    assert trimmed.point == ((3.0, 4.0),)
    assert trimmed.quantiles["0.1"] == ((2.0, 3.0),)
    assert trimmed.quantiles["0.9"] == ((4.0, 5.0),)
    assert trimmed.paths == (((3.5, 4.5),),)
    assert scored_run(run, stamps[0], stamps[3]) is run


def test_graph_horizon_override_reaches_both_forecast_nodes():
    snapshot = freeze(public_rows(), START + DAY * 40)
    graph = build_forecast_graph(
        "downloads", snapshot, SELECTION, "1d", graph_id="g", horizon=4
    )
    horizons = {
        node.node_id: node.config["horizon"]
        for node in graph.nodes
        if node.kind == "forecast"
    }
    assert horizons == {"baseline": 4, "model": 4}


def test_public_report_documents_the_effective_horizon(tmp_path):
    plan = prepare_public()
    runtime, store, _ = setup(tmp_path, plan)
    report = execute(runtime, store, plan)
    assert any("start 3 steps after the origin" in text for text in report.assumptions)
