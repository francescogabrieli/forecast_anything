"""jsDelivr requests: unknown packages are refused and real zeros are kept."""

import io
import json
from datetime import UTC, date, datetime

import pytest

from forecast_anything.connectors import public
from forecast_anything.contracts import DomainError, PublicSourceRequest
from forecast_anything.sources.profiling import ingest_source

TODAY = date(2026, 10, 24)


def spec(target="widgets", **extra):
    return public.public_source_spec(
        PublicSourceRequest(
            source_id="series", provider="jsdelivr_requests", target=target, **extra
        )
    )


def payload(dates, *, rank=12, total=9):
    return {"hits": {"rank": rank, "total": total, "dates": dates}}


@pytest.fixture
def serve(monkeypatch):
    calls = []

    def use(answer):
        def fetch(url):
            calls.append(url)
            return answer

        monkeypatch.setattr(public, "fetch_json", fetch)
        return calls

    monkeypatch.setattr(public, "_today", lambda: TODAY)
    return use


def test_target_is_an_npm_name_and_the_history_is_a_rolling_year(serve):
    calls = serve(payload({}))
    built = spec(" @acme/widgets ")
    assert '"start":null' in built.location
    assert built.mapping["series_id"] == {"constant": "jsdelivr_requests/@acme/widgets"}
    assert built.mapping["unit"] == {"constant": "requests"}
    assert public.load_public_series(built) == ()
    assert calls == [
        "https://data.jsdelivr.com/v1/stats/packages/npm/@acme/widgets?period=year"
    ]


@pytest.mark.parametrize("target", ["React", "../x", "a b", "gh/user/repo", "a?b"])
def test_targets_outside_the_npm_grammar_are_refused(target):
    with pytest.raises(DomainError) as error:
        spec(target)
    assert error.value.code == "invalid_public_target"
    assert error.value.details == {"provider": "jsdelivr_requests"}


def test_the_read_goes_through_the_host_allowlist(monkeypatch):
    urls = []

    class Opener:
        def open(self, request, timeout):
            urls.append(request.full_url)
            return io.BytesIO(json.dumps(payload({"2026-10-20": 4})).encode())

    monkeypatch.setattr(public, "_today", lambda: TODAY)
    monkeypatch.setattr(public, "build_opener", lambda *handlers: Opener())
    assert public.load_public_series(spec("@acme/widgets")) == (
        {"date": "2026-10-20", "value": 4},
    )
    assert urls == [
        "https://data.jsdelivr.com/v1/stats/packages/npm/@acme/widgets?period=year"
    ]


# A real package that nobody requested all year gets this same answer.
def test_an_unknown_package_is_refused_instead_of_read_as_zeros(serve):
    serve(payload({"2026-10-20": 0, "2026-10-21": 0}, rank=None, total=0))
    with pytest.raises(DomainError) as error:
        public.load_public_series(spec())
    assert error.value.code == "source_unavailable"
    assert error.value.details == {"reason": "public_target_not_found"}


def test_only_a_zero_total_without_a_rank_means_unknown(serve):
    serve(payload({"2026-10-20": 0, "2026-10-21": 3}, rank=None, total=3))
    assert public.load_public_series(spec()) == (
        {"date": "2026-10-20", "value": 0},
        {"date": "2026-10-21", "value": 3},
    )


def test_start_bounds_the_history(serve):
    serve(payload({"2026-10-19": 2, "2026-10-20": 3}))
    assert public.load_public_series(spec(start=date(2026, 10, 20))) == (
        {"date": "2026-10-20", "value": 3},
    )


def test_a_snapshot_keeps_the_zero_and_states_the_assumptions(serve):
    serve(payload({"2026-10-20": 4, "2026-10-21": 0, "2026-10-22": 5}))
    snapshot = ingest_source(spec(), datetime(2026, 10, 23, 12, tzinfo=UTC))
    # The 22nd is usable only on the 24th.
    assert [(o.event_time.day, o.value) for o in snapshot.observations] == [
        (20, 4),
        (21, 0),
    ]
    assert any("both are refused" in item for item in snapshot.assumptions)


def test_a_real_package_keeps_its_zero_day_and_gaps(serve):
    serve(payload({"2026-10-20": 4, "2026-10-21": 0, "2026-10-23": 5, "2026-10-24": 1}))
    assert public.load_public_series(spec()) == (
        {"date": "2026-10-20", "value": 4},
        {"date": "2026-10-21", "value": 0},
        {"date": "2026-10-23", "value": 5},
    )


@pytest.mark.parametrize(
    "answer",
    [
        [],
        {"hits": []},
        {"hits": {"dates": {"2026-10-20": 1}}},
        payload([]),
        payload({"2026-10-20": 1}, total="9"),
        payload({"20 Oct": 1}),
        payload({"2026-10-20": 1, "20261020": 2}),
        payload({"2026-10-20": 1, "2026-10-21": -1}),
        payload({"2026-10-20": 1.5}),
        payload({"2026-10-20": True}),
        payload({"2026-10-20": None}, rank=None, total=0),
    ],
)
def test_unexpected_payloads_fail_the_whole_read(serve, answer):
    serve(answer)
    with pytest.raises(DomainError) as error:
        public.load_public_series(spec())
    assert error.value.code == "invalid_source_data"
