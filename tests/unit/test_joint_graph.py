from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import NormalDist
from tempfile import TemporaryDirectory

import numpy as np

from forecast_anything.contracts import (
    Capabilities,
    ForecastResult,
    GraphSpec,
    Node,
    Observation,
)
from forecast_anything.operators import register_builtin_operators
from forecast_anything.runtime import Runtime
from forecast_anything.store import Ledger
from forecast_anything.temporal import freeze
from forecast_anything.uncertainty.joint_marginals import inverse_cdf
from forecast_anything.uncertainty.joint_provider import DECLARED_LEVELS

T = datetime(2026, 11, 1, tzinfo=UTC)
HORIZON = 3
OPTIONS = {
    "method": "seasonal_naive_gaussian_copula",
    "samples": 2000,
    "seed": 11,
    "seasonal_period": 24,
}


class QuantileFixture:
    """Test double: marginal quantiles around each series' last value, sd 1 (no model)."""

    def capabilities(self) -> Capabilities:
        return Capabilities(
            provider_id="quantile_fixture",
            provider_revision="1",
            representations=("point", "marginal_quantiles"),
            supports_known_future=False,
        )

    def forecast(self, request) -> ForecastResult:
        series = []
        for observation in request.snapshot.observations:
            if observation.series_id not in series:
                series.append(observation.series_id)
        last = {
            sid: max(
                (o for o in request.snapshot.observations if o.series_id == sid),
                key=lambda o: o.event_time,
            ).value
            for sid in series
        }
        last_time = max(o.event_time for o in request.snapshot.observations)
        times = tuple(
            last_time + timedelta(hours=k + 1) for k in range(request.horizon)
        )
        normal = NormalDist()
        quantiles = {
            f"{level:.2f}": tuple(
                tuple(float(last[sid] + normal.inv_cdf(level)) for _ in times)
                for sid in series
            )
            for level in DECLARED_LEVELS
        }
        return ForecastResult(
            provider_id="quantile_fixture",
            provider_revision="1",
            series_ids=tuple(series),
            timestamps=times,
            units=tuple("kW" for _ in series),
            point=tuple(tuple(float(last[sid]) for _ in times) for sid in series),
            quantiles=quantiles,
            paths=None,
            sample_group_id=None,
            assumptions=("quantile fixture",),
        )


def _snapshot(hours=240, seed=5):
    rng = np.random.default_rng(seed)
    shared = rng.normal(size=hours).cumsum() * 0.2
    observations = []
    for sid, extra in (("a", 0.0), ("b", 0.3)):
        own = rng.normal(size=hours) * 0.15
        values = 20 + shared + own + extra
        for step in range(hours):
            when = T - timedelta(hours=hours - step)
            observations.append(
                Observation(
                    series_id=sid,
                    event_time=when,
                    available_at=when,
                    revision="1",
                    value=float(values[step]),
                    unit="kW",
                )
            )
    return freeze(tuple(observations), T)


def _graph(options=None, operator="any_exceed", threshold=21.0, with_event=True):
    prediction_config = {
        "provider": "quantile_fixture",
        "history": "history",
        "horizon": HORIZON,
        "frequency": "1h",
        "relation_type": {"history": "statistical"},
    }
    if options is not None:
        prediction_config["options"] = {"joint_paths": options}
    nodes = [
        Node(
            node_id="history",
            kind="source",
            inputs=(),
            config={
                "source_id": "data",
                "series_ids": ["a", "b"],
                "units": ["kW", "kW"],
                "frequency": "1h",
            },
        ),
        Node(
            node_id="prediction",
            kind="forecast",
            inputs=("history",),
            config=prediction_config,
        ),
        Node(
            node_id="total",
            kind="transform",
            inputs=("prediction",),
            config={
                "operator": "sum_aligned",
                "relation_type": {"prediction": "accounting"},
            },
        ),
        Node(
            node_id="event",
            kind="event",
            inputs=("total",),
            config={
                "operator": operator,
                "relation_type": {"total": "statistical"},
                "parameters": {
                    "bindings": {"value": "total"},
                    "threshold": threshold,
                    "comparator": "gt",
                },
            },
        ),
    ]
    if not with_event:
        nodes = nodes[:2]
    return GraphSpec(graph_id="joint-graph", version=1, nodes=tuple(nodes))


def _run(graph, snapshot):
    with TemporaryDirectory() as temp:
        ledger = Ledger(Path(temp) / "state.db")
        runtime = Runtime(
            ledger,
            {"quantile_fixture": QuantileFixture()},
            register_builtin_operators(),
            lambda: T,
        )
        return runtime.run(graph, {"data": snapshot}, T, "joint-run")


def test_joint_paths_flow_through_sum_and_event_and_are_deterministic():
    snapshot = _snapshot()
    first = _run(_graph(OPTIONS), snapshot)
    second = _run(_graph(OPTIONS), snapshot)

    assert first.state == "completed"
    prediction = first.results["prediction"]
    assert prediction.paths is not None and len(prediction.paths) == OPTIONS["samples"]
    assert prediction.quantiles is None
    assert first.results["event"].point == second.results["event"].point


def test_correlated_series_give_a_probability_different_from_independence():
    snapshot = _snapshot()
    marginal = QuantileFixture().forecast(_request_for(snapshot))
    threshold = float(np.max(np.asarray(marginal.point))) + 0.5
    issued = _run(_graph(OPTIONS, threshold=threshold), snapshot)
    joint_probability = issued.results["event"].point[0][0]

    grid = np.stack(
        [np.asarray(marginal.quantiles[f"{level:.2f}"]) for level in DECLARED_LEVELS],
        axis=-1,
    ).reshape(-1, len(DECLARED_LEVELS))
    rng = np.random.default_rng(0)
    independent = inverse_cdf(
        np.asarray(DECLARED_LEVELS),
        grid,
        rng.random((OPTIONS["samples"], grid.shape[0])),
    ).reshape(OPTIONS["samples"], 2, HORIZON)
    # any_exceed is evaluated on every cell (series and lead), not on summed totals.
    independent_probability = float(np.mean(independent.max(axis=(1, 2)) > threshold))

    assert 0.0 < joint_probability < 1.0
    assert abs(joint_probability - independent_probability) > 0.02


def test_without_the_option_the_node_is_unchanged_and_has_no_paths():
    issued = _run(_graph(None, with_event=False), _snapshot())

    assert issued.state == "completed"
    assert issued.results["prediction"].paths is None
    assert issued.results["prediction"].quantiles is not None


def test_an_event_without_the_option_is_refused_at_compile_time():
    try:
        _run(_graph(None), _snapshot())
    except Exception as error:
        assert getattr(error, "code", None) == "unsupported_representation"
        assert getattr(error, "details", {}).get("node_id") == "event"
    else:
        raise AssertionError("any_exceed over marginal quantiles must be refused")


def test_invalid_joint_options_fail_at_compile_time_with_a_domain_code():
    try:
        _run(_graph({**OPTIONS, "method": "timestral_error_schaake"}), _snapshot())
    except Exception as error:  # DomainError is raised by compile_graph
        assert getattr(error, "code", None) == "unsupported_joint_method"
    else:
        raise AssertionError("invalid joint method must not compile")


def _request_for(snapshot):
    from forecast_anything.contracts import ForecastRequest

    return ForecastRequest(
        snapshot=snapshot,
        horizon=HORIZON,
        frequency="1h",
        known_future=None,
        options={},
    )


def test_summing_two_independently_sampled_nodes_is_refused_not_treated_as_independent():
    def forecast_node(node_id, seed):
        return Node(
            node_id=node_id,
            kind="forecast",
            inputs=("history",),
            config={
                "provider": "quantile_fixture",
                "history": "history",
                "horizon": HORIZON,
                "frequency": "1h",
                "relation_type": {"history": "statistical"},
                "options": {"joint_paths": {**OPTIONS, "seed": seed}},
            },
        )

    base = _graph(OPTIONS, with_event=False)
    nodes = [node for node in base.nodes if node.node_id != "prediction"]
    nodes += [forecast_node("first", 1), forecast_node("second", 2)]
    nodes.append(
        Node(
            node_id="total",
            kind="transform",
            inputs=("first", "second"),
            config={
                "operator": "sum_aligned",
                "relation_type": {"first": "accounting", "second": "accounting"},
            },
        )
    )
    graph = GraphSpec(graph_id="joint-sum", version=1, nodes=tuple(nodes))
    with TemporaryDirectory() as temp:
        ledger = Ledger(Path(temp) / "state.db")
        runtime = Runtime(
            ledger,
            {"quantile_fixture": QuantileFixture()},
            register_builtin_operators(),
            lambda: T,
        )
        issued = runtime.run(graph, {"data": _snapshot()}, T, "joint-sum-run")
        failures = [
            e.payload for e in ledger.events_after(0, 200) if e.kind == "run_failed"
        ]
    assert issued.state == "failed"
    assert failures and failures[0]["error"]["code"] == "incompatible_samples"
