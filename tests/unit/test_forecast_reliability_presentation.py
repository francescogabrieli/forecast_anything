from datetime import UTC, datetime, timedelta

from forecast_anything.contracts import ForecastResult, RunRecord
from forecast_anything.presentations import present_run

RECORD = (
    "pipeline_auto_selection=pipeline_timestral_123m; level=3; "
    "selection_reliability=high; "
    "selection_reliability_reason=all_blocks_won_and_margin_significant"
)


def _run(assumptions):
    now = datetime(2026, 11, 7, tzinfo=UTC)
    result = ForecastResult(
        provider_id="pipeline_auto",
        provider_revision="synthetic-v1",
        series_ids=("sales",),
        timestamps=(now + timedelta(days=1), now + timedelta(days=2)),
        units=("count",),
        point=((1.0, 2.0),),
        quantiles=None,
        paths=None,
        sample_group_id=None,
        assumptions=assumptions,
    )
    return RunRecord(
        primary_node_id="model",
        run_id="run",
        graph_id="user-defined",
        graph_version=1,
        as_of=now,
        snapshot_ids=(),
        requested_provider={"model": "pipeline_auto"},
        actual_provider={"model": "pipeline_auto"},
        state="succeeded",
        results={"model": result},
        evidence_ids=(),
        scenario_id=None,
        parent_run_id=None,
    )


def test_presentation_exposes_the_reliability_of_the_primary_result():
    presentation = present_run(_run(("synthetic fixture", RECORD)))

    assert presentation.selection_reliability == "high"


def test_presentation_without_a_decision_record_has_no_reliability_field():
    presentation = present_run(_run(("synthetic fixture",)))

    assert presentation.selection_reliability is None
    assert "selection_reliability" not in presentation.model_dump(mode="json")
