"""crates.io downloads: both lists are summed and today is left out."""

from datetime import UTC, date, datetime
from urllib.error import HTTPError

import pytest

from forecast_anything.connectors import public
from forecast_anything.contracts import DomainError, PublicSourceRequest
from forecast_anything.sources.profiling import ingest_source

TODAY = date(2026, 10, 24)


def spec(target="acme_widgets", **extra):
    return public.public_source_spec(
        PublicSourceRequest(
            source_id="series", provider="crates_downloads", target=target, **extra
        )
    )


def recent(version, when, downloads):
    return {"version": version, "date": when, "downloads": downloads}


def other(when, downloads):
    return {"date": when, "downloads": downloads}


def payload(versions, extra):
    return {"version_downloads": versions, "meta": {"extra_downloads": extra}}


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


def test_equivalent_spellings_share_one_canonical_target(serve):
    calls = serve(payload([], []))
    built = spec(" Acme-Widgets ")
    assert built == spec("acme_widgets")
    assert '"start":null' in built.location
    assert built.mapping["series_id"] == {"constant": "crates_downloads/acme_widgets"}
    assert public.load_public_series(built) == ()
    assert calls == ["https://crates.io/api/v1/crates/acme_widgets/downloads"]


@pytest.mark.parametrize(
    "target", ["1serde", "_x", "a/b", "../x", "a b", "a.b", "a" * 65, "  ", "\u212a"]
)
def test_targets_outside_the_grammar_are_refused(target):
    with pytest.raises(DomainError) as error:
        spec(target)
    assert error.value.code == "invalid_public_target"
    assert error.value.details == {"provider": "crates_downloads"}


def test_both_lists_are_summed_and_today_is_left_out(serve):
    serve(
        payload(
            [
                recent(1, "2026-10-20", 3),
                recent(2, "2026-10-20", 4),
                recent(2, "2026-10-22", 0),
                recent(2, "2026-10-23", 5),
                recent(2, "2026-10-24", 1),
            ],
            [other("2026-10-20", 10), other("2026-10-19", 2), other("2026-10-24", 1)],
        )
    )
    # The 21st has no row and the 22nd is a reported zero: both are zeros.
    assert public.load_public_series(spec()) == (
        {"date": "2026-10-19", "value": 2},
        {"date": "2026-10-20", "value": 17},
        {"date": "2026-10-21", "value": 0},
        {"date": "2026-10-22", "value": 0},
        {"date": "2026-10-23", "value": 5},
    )


def test_start_bounds_the_history(serve):
    serve(payload([recent(1, "2026-10-20", 3)], [other("2026-10-19", 2)]))
    assert public.load_public_series(spec(start=date(2026, 10, 20))) == (
        {"date": "2026-10-20", "value": 3},
        {"date": "2026-10-21", "value": 0},
        {"date": "2026-10-22", "value": 0},
        {"date": "2026-10-23", "value": 0},
    )


def test_a_start_after_the_first_reported_day_keeps_its_leading_zeros(serve):
    serve(payload([recent(1, "2026-10-19", 3), recent(1, "2026-10-22", 4)], []))
    assert public.load_public_series(spec(start=date(2026, 10, 21))) == (
        {"date": "2026-10-21", "value": 0},
        {"date": "2026-10-22", "value": 4},
        {"date": "2026-10-23", "value": 0},
    )


def test_a_crate_first_reported_today_has_no_complete_day(serve):
    serve(payload([recent(1, "2026-10-24", 3)], []))
    assert public.load_public_series(spec()) == ()


def test_a_day_without_a_row_is_a_zero_in_the_snapshot(serve):
    serve(payload([recent(1, "2026-10-19", 3)], [other("2026-10-21", 2)]))
    snapshot = ingest_source(spec(), datetime(2026, 10, 24, tzinfo=UTC))
    assert [(o.event_time.day, o.value) for o in snapshot.observations] == [
        (19, 3),
        (20, 0),
        (21, 2),
        (22, 0),
    ]
    assert any("an outage cannot be told" in item for item in snapshot.assumptions)


def test_an_unknown_crate_is_reported_as_not_found(monkeypatch):
    class Opener:
        def open(self, request, timeout):
            assert request.host == "crates.io"
            raise HTTPError(request.full_url, 404, "Not Found", None, None)

    monkeypatch.setattr(public, "build_opener", lambda *handlers: Opener())
    with pytest.raises(DomainError) as error:
        public.load_public_series(spec("no_such_crate"))
    assert error.value.code == "source_unavailable"
    assert error.value.details == {"status": 404, "reason": "public_target_not_found"}


GOOD = recent(1, "2026-10-20", 3)


@pytest.mark.parametrize(
    "answer",
    [
        [],
        {"version_downloads": [GOOD]},
        {"version_downloads": [GOOD], "meta": []},
        {"meta": {"extra_downloads": []}},
        payload([GOOD], {}),
        payload([GOOD, None], []),
        payload([GOOD], [None]),
        payload([other("2026-10-20", 3)], []),
        payload([GOOD, recent(2, "20 Oct", 1)], []),
        payload([GOOD, recent(2, "2026-10-20", -1)], []),
        payload([GOOD], [other("2026-10-20", True)]),
        payload([GOOD, recent(1, "2026-10-20", 4)], []),
        payload([GOOD], [other("2026-10-20", 1), other("2026-10-20", 2)]),
    ],
)
def test_unexpected_payloads_fail_the_whole_read(serve, answer):
    serve(answer)
    with pytest.raises(DomainError) as error:
        public.load_public_series(spec())
    assert error.value.code == "invalid_source_data"
