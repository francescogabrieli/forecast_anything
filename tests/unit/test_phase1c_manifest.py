import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from benchmarks.compare_timestral import DATASET_REVISION, INPUT_SHA256


def test_phase1c_requires_all_pinned_gift_inputs():
    manifest = json.loads(
        (
            Path(__file__).resolve().parents[2] / "benchmarks/phase1c-manifest.yaml"
        ).read_text()
    )
    gift = {
        name.removeprefix("gift_"): config
        for name, config in manifest["datasets"].items()
        if name.startswith("gift_")
    }

    assert set(gift) == set(INPUT_SHA256)
    for dataset, config in gift.items():
        assert config["optional"] is False
        assert config["source_revision"] == DATASET_REVISION
        assert config["sha256"] == INPUT_SHA256[dataset]
        assert config["min_selection_origins"] >= 1


def test_phase1c_manifest_sets_required_validation_origin_counts():
    manifest = json.loads(
        (
            Path(__file__).resolve().parents[2] / "benchmarks/phase1c-manifest.yaml"
        ).read_text()
    )
    datasets = manifest["datasets"]

    assert datasets["m5_hierarchy"]["min_selection_origins"] >= 50
    assert datasets["energy_active"]["min_selection_origins"] >= 50
    assert datasets["energy_reactive"]["min_selection_origins"] >= 50
    assert datasets["wikipedia"]["min_selection_origins"] >= 50
    assert datasets["m4_daily"]["min_selection_origins"] >= 12
