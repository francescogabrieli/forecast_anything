"""invalid_source_row names the failing role and reason, never the cell value."""

import pytest

from forecast_anything.contracts import DomainError, SourceSpec
from forecast_anything.sources.profiling import _observations_from_rows

MAPPING = {
    "series_id": {"constant": "shop"},
    "event_time": "date",
    "available_at": "date",
    "revision": {"constant": "1"},
    "value": "sales",
    "unit": {"constant": "units"},
    "frequency": {"constant": "1d"},
    "timezone": {"constant": "UTC"},
    "calendar": {"constant": "gregorian"},
    "missing_values": {"constant": [""]},
}


def spec(**overrides):
    return SourceSpec(
        source_id="shop",
        kind="csv",
        location="/data/shop.csv",
        refresh_seconds=86400,
        mapping={**MAPPING, **overrides},
    )


def failure(source, rows):
    with pytest.raises(DomainError) as raised:
        _observations_from_rows(source, rows)
    assert raised.value.code == "invalid_source_row"
    return raised.value.details


def test_valid_rows_parse():
    rows = [{"date": "2026-03-01", "sales": 10}, {"date": "2026-03-02", "sales": 12}]
    assert len(_observations_from_rows(spec(), rows)) == 2


def test_numeric_revision_constant_is_named():
    details = failure(
        spec(revision={"constant": 0}), [{"date": "2026-03-01", "sales": 1}]
    )
    assert details == {"row": 1, "reason": "invalid_type", "field": "revision"}


def test_bad_timestamp_names_the_role_without_the_value():
    details = failure(
        spec(), [{"date": "2026-03-01", "sales": 1}, {"date": "soon", "sales": 2}]
    )
    assert details == {"row": 2, "reason": "invalid_timestamp", "field": "event_time"}
    assert "soon" not in str(details)


def test_missing_value_cell_names_value():
    details = failure(spec(), [{"date": "2026-03-01", "sales": None}])
    assert details == {"row": 1, "reason": "invalid_value", "field": "value"}
