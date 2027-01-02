import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

pytest.importorskip("resource", reason="the benchmark runners need Unix")

from benchmarks.phase5_equivalence import (
    CLASSICAL_STATSFORECAST,
    classify_differences,
    equivalence_record,
)

PATH = CLASSICAL_STATSFORECAST.path
OLD = CLASSICAL_STATSFORECAST.recorded_sha256
NEW = CLASSICAL_STATSFORECAST.current_sha256
OTHER = "src/forecast_anything/providers/classical.py"
SHA_OTHER = "07ac43eb18cd22f96a070c17d2b28a7ac59a3378159906708b22854d48bea07b"


def _identity(hashes):
    return {"manifest_sha256": "m", "source_sha256": dict(hashes)}


def test_the_declared_pair_pins_the_exact_hashes_recorded_at_8fb8a61_and_head():
    assert OLD == "9a528d73c2be042e6f6e4cfda573da22b46cdf93358a83ff4da44ed73a38c2d3"
    assert NEW == "bf6f62846457aac3dfc2a198ea84e917beeb8719aff25755638f917887763fc9"
    assert CLASSICAL_STATSFORECAST.recorded_commit == "8fb8a61"
    assert CLASSICAL_STATSFORECAST.current_commit == "6882281"
    assert CLASSICAL_STATSFORECAST.reason == "type-only mypy fix"


def test_only_the_declared_pair_of_hashes_is_accepted():
    recorded = _identity({PATH: OLD, OTHER: SHA_OTHER})
    current = _identity({PATH: NEW, OTHER: SHA_OTHER})

    accepted, blocking = classify_differences(recorded, current)

    assert accepted == [f".source_sha256.{PATH}"]
    assert blocking == []


def test_a_different_current_hash_for_the_same_file_blocks_the_reuse():
    recorded = _identity({PATH: OLD})
    current = _identity({PATH: "0" * 64})

    accepted, blocking = classify_differences(recorded, current)

    assert accepted == []
    assert blocking == [f".source_sha256.{PATH}"]


def test_a_different_recorded_hash_for_the_same_file_blocks_the_reuse():
    recorded = _identity({PATH: "1" * 64})
    current = _identity({PATH: NEW})

    accepted, blocking = classify_differences(recorded, current)

    assert accepted == []
    assert blocking == [f".source_sha256.{PATH}"]


def test_any_other_file_difference_blocks_even_when_the_declared_pair_matches():
    recorded = _identity({PATH: OLD, OTHER: SHA_OTHER})
    current = _identity({PATH: NEW, OTHER: "2" * 64})

    accepted, blocking = classify_differences(recorded, current)

    assert accepted == [f".source_sha256.{PATH}"]
    assert blocking == [f".source_sha256.{OTHER}"]


def test_equivalence_record_documents_the_path_hashes_commits_and_reason():
    (record,) = equivalence_record()

    assert record == {
        "path": PATH,
        "recorded_sha256": OLD,
        "current_sha256": NEW,
        "recorded_commit": "8fb8a61",
        "current_commit": "6882281",
        "reason": "type-only mypy fix",
    }
