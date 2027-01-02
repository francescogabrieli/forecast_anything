import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

pytest.importorskip("resource", reason="the benchmark runners need Unix")

from benchmarks.frozen_splits import freeze_calendar, write_frozen_calendar
from benchmarks.prepare import prepare_suite
from benchmarks.run import run_suite

MANIFEST = Path("tests/fixtures/benchmarks/manifest.yaml")


def test_dataset_filter_validates_full_frozen_split_before_scoring(tmp_path):
    output = tmp_path / "run"
    prepared = output / "data"
    prepare_suite(MANIFEST, prepared)
    split_file = tmp_path / "split.json"
    split = freeze_calendar(MANIFEST, prepared)
    write_frozen_calendar(split_file, split)
    report = run_suite(
        MANIFEST, output, ("baseline",), split_file=split_file, datasets=("activity",)
    )
    assert set(json.loads(report.read_text())["datasets"]) == {"activity"}

    split["datasets"]["retail"]["horizon"] = -1
    write_frozen_calendar(split_file, split)
    with pytest.raises(ValueError, match="frozen split mismatch"):
        run_suite(
            MANIFEST,
            output,
            ("baseline",),
            split_file=split_file,
            datasets=("activity",),
        )
