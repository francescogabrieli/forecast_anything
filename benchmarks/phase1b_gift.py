"""Read allowlisted GIFT-Eval development Arrow inputs."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

from forecast_anything.providers.base import frequency_step

from .phase1b_io import row
from .prepare import digest

GIFT_DEVELOPMENT = ("hospital", "car_parts_with_missing", "m4_hourly")


def gift_development_files(directory: Path) -> dict[str, Path]:
    """Return only the development Arrow files used by compare_timestral."""
    directory = Path(directory)
    return {
        name: path
        for name in GIFT_DEVELOPMENT
        if (path := directory / f"{name}.arrow").is_file()
    }


def gift_rows(
    path: Path,
    dataset: str,
    config: dict,
    *,
    cutoffs: dict[str, datetime] | None = None,
    calendar_only: bool = False,
) -> tuple[list[dict], dict]:
    """Select series by stable ID hash and materialize only scorable values."""
    if digest(path) != config["sha256"]:
        raise ValueError(f"GIFT-Eval input checksum mismatch: {dataset}")
    try:
        import pyarrow as pa
    except ImportError as error:
        raise RuntimeError(
            "install PyArrow to read local GIFT-Eval Arrow files"
        ) from error
    with pa.memory_map(str(path)) as source:
        table = pa.ipc.open_stream(source).read_all()
    targets = table.column("target").combine_chunks()
    target_type = targets.type
    nested = pa.types.is_list(target_type.value_type) or pa.types.is_large_list(
        target_type.value_type
    )
    samples = []
    item_ids = table.column("item_id").to_pylist()
    for row_index, item_id in enumerate(item_ids):
        item = targets[row_index]
        sequences = (
            [item.values[index] for index in range(len(item.values))]
            if nested
            else [item]
        )
        for sequence_index, values in enumerate(sequences):
            identifier = f"{item_id}:{sequence_index}"
            rank = hashlib.sha256(identifier.encode()).digest()
            samples.append((rank, identifier, values.values))
    samples.sort(key=lambda item: item[0])
    selected = samples[: config["series_per_dataset"]]
    start = datetime(2000, 1, 1, tzinfo=UTC)
    step = frequency_step(config["frequency"])
    rows = []
    ids = []
    for _, identifier, values in selected:
        series_id = f"{dataset}:{identifier}"
        ids.append(series_id)
        cutoff = None if cutoffs is None else cutoffs.get(series_id)
        count = (
            0
            if calendar_only or cutoff is None
            else min(len(values), max(0, int((cutoff - start) / step) + 1))
        )
        prefix = values.slice(0, count).to_pylist() if count else ()
        rows.extend(
            row(
                series_id,
                start + step * index,
                float(value) if np.isfinite(value) else None,
                "value",
            )
            for index, value in enumerate(prefix)
        )
        rows.extend(
            row(series_id, start + step * index, None, "value")
            for index in range(count, len(values))
        )
    return rows, {
        "series_ids": ids,
        "series_count": len(selected),
        "selection": "first deterministic SHA-256 IDs; values limited to frozen exploration and selection cutoffs",
    }
