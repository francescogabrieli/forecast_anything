"""Read point-in-time outcome vintages and quantile forecasts from the Phase 0 ledger."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from itertools import groupby
from pathlib import Path

import numpy as np

from forecast_anything.contracts import ForecastResult
from forecast_anything.evaluation.conformal import CalibrationCell, QuantileGrid

from .frozen_splits import _hash_json
from .leaderboard import _assert_holdout_reserved
from .prepare import digest, load_manifest

PROVIDER = "timestral"
SPLITS = ("exploration", "selection")
PINS = Path(__file__).resolve().parents[1] / "integrations/models.lock.json"


def source_metadata(source, manifest, split_file):
    _assert_holdout_reserved(source)
    report = json.loads((source / "report.json").read_text())
    frozen = json.loads(split_file.read_text())
    config = load_manifest(manifest)["datasets"]
    if (
        report["frozen_splits"]["split_sha256"] != frozen["split_sha256"]
        or report["manifest_sha256"] != digest(manifest)
        or frozen["manifest_sha256"] != digest(manifest)
        or set(config) != set(frozen["datasets"])
        or set(config) != set(report["datasets"])
        or set(report["score_splits"]) != set(SPLITS)
    ):
        raise ValueError(
            "calibration requires a complete development/validation Phase 0 replay"
        )
    calendar = json.loads((source / "frozen_calendar.json").read_text())
    for name, dataset in frozen["datasets"].items():
        recorded = calendar[name]
        if _hash_json(recorded["timestamps"]) != dataset["calendar_sha256"]:
            raise ValueError(f"calendar differs from frozen split for {name}")
        for split in (*SPLITS, "final"):
            if (
                _hash_json(recorded["origins"][split])
                != dataset["origin_sha256"][split]
            ):
                raise ValueError(f"origins differ from frozen split for {name}/{split}")
    forecast_file = source / "forecasts.jsonl"
    if forecast_file.exists():
        with forecast_file.open() as stream:
            if any(
                json.loads(line)["split"] == "final" for line in stream if line.strip()
            ):
                raise ValueError("holdout forecast rows are forbidden")
    return config, frozen, calendar, report


def _panels(path):
    with path.open() as stream:
        for line in stream:
            if line.strip():
                yield json.loads(line)


def _read_archive_row(db, panel):
    item = db.execute(
        """
        SELECT runs.idempotency_key, runs.content, snapshots.content
        FROM evaluations
        JOIN runs ON runs.run_id = evaluations.run_id
        JOIN snapshots ON snapshots.snapshot_id = evaluations.actuals_snapshot_id
        WHERE evaluations.evaluation_id = ? AND runs.run_id = ?
            AND snapshots.snapshot_id = ?
        """,
        (panel["evaluation_id"], panel["run_id"], panel["actuals_snapshot_id"]),
    ).fetchone()
    if item is None:
        raise ValueError("archived forecast or actuals snapshot is missing")
    run_key, run_content, snapshot_content = item
    run = json.loads(run_content)
    if run["state"] != "completed" or datetime.fromisoformat(
        run["as_of"]
    ) != datetime.fromisoformat(panel["origin"]):
        raise ValueError("archived forecast issuance differs from its residual panel")
    return (
        run_key,
        ForecastResult.model_validate(run["results"]["baseline"]),
        json.loads(snapshot_content),
    )


def _window(db, panel, name, targets, manifest_sha, config, revision):
    origin = datetime.fromisoformat(panel["origin"])
    series_id, unit = config["series_id"], config["unit"]
    run_key, forecast, snapshot = _read_archive_row(db, panel)
    if (
        panel["provider"] != PROVIDER
        or panel["provider_revision"] != revision
        or panel["manifest_sha256"] != manifest_sha
        or panel["series_ids"] != [series_id]
        or run_key != f"benchmark:{manifest_sha}:{name}:{panel['origin']}:{PROVIDER}"
        or forecast.provider_id != PROVIDER
        or forecast.provider_revision != revision
        or forecast.series_ids != (series_id,)
        or forecast.units != (unit,)
        or not forecast.quantiles
        or forecast.point is None
        or forecast.timestamps != targets
        or tuple(map(datetime.fromisoformat, panel["target_timestamps"])) != targets
    ):
        raise ValueError(
            "archived forecast differs from frozen provider, calendar, or series"
        )
    labels = sorted(forecast.quantiles, key=float)
    if len({float(label) for label in labels}) != len(labels):
        raise ValueError("equal quantile levels in archived forecast")
    grid = tuple(map(float, labels))
    quantiles = np.asarray([forecast.quantiles[key][0] for key in labels]).T
    observations = snapshot["observations"]
    if len(observations) != len(targets) or len(panel["errors"]) != 1:
        raise ValueError("archived outcomes are incomplete")
    errors = panel["errors"][0]
    cells = []
    for index, (observation, target) in enumerate(
        zip(observations, targets, strict=True)
    ):
        actual = float(observation["value"])
        if (
            observation["series_id"] != series_id
            or observation["unit"] != unit
            or datetime.fromisoformat(observation["event_time"]) != target
            or actual - forecast.point[0][index] != errors[index]
        ):
            raise ValueError("archived outcome differs from the matched residual panel")
        cells.append(
            CalibrationCell(
                panel["split"],
                origin,
                target,
                datetime.fromisoformat(observation["available_at"]),
                quantiles[index],
                actual,
            )
        )
    if max(cell.available_at for cell in cells) != datetime.fromisoformat(
        panel["available_at"]
    ):
        raise ValueError("snapshot availability differs from its residual panel")
    return grid, cells


def read_series(source, metadata):
    config, frozen, calendar, report = metadata
    pins = json.loads(PINS.read_text())[PROVIDER]
    revision = f"{pins['weights']['repo']}@{pins['weights']['revision']};code={pins['code']['revision']}"
    ledger = (source / "ledger.sqlite").resolve()
    if not ledger.is_file() or (
        ledger.with_name("ledger.sqlite-wal").exists()
        and ledger.with_name("ledger.sqlite-wal").stat().st_size
    ):
        raise ValueError("provide the checkpointed Phase 0 SQLite ledger")
    ledger_uri = ledger.as_uri() + "?mode=ro&immutable=1"
    seen = set()
    with closing(sqlite3.connect(ledger_uri, uri=True)) as db:
        for name, panels in groupby(
            _panels(source / f"residuals.{PROVIDER}.jsonl"),
            key=lambda panel: panel["dataset"],
        ):
            if name in seen or name not in config:
                raise ValueError("residual panels must be grouped by known dataset")
            seen.add(name)
            recorded = calendar[name]
            dates = tuple(map(datetime.fromisoformat, recorded["timestamps"]))
            indices = {
                value: index for index, value in enumerate(recorded["timestamps"])
            }
            eligible = {split: set(recorded["origins"][split]) for split in SPLITS}
            matched = {split: set() for split in SPLITS}
            horizon = frozen["datasets"][name]["horizon"]
            windows = []
            levels = None
            for panel in panels:
                split, origin = panel["split"], panel["origin"]
                if (
                    split not in eligible
                    or origin not in eligible[split]
                    or origin in matched[split]
                ):
                    raise ValueError("unfrozen, duplicate or holdout residual panel")
                matched[split].add(origin)
                start = indices[origin] + 1
                grid, cells = _window(
                    db,
                    panel,
                    name,
                    dates[start : start + horizon],
                    frozen["manifest_sha256"],
                    config[name],
                    revision,
                )
                if levels is not None and levels != grid:
                    raise ValueError("provider quantile grid changed within a series")
                levels = grid
                windows.append(cells)
            outcomes = report["datasets"][name]["providers"][PROVIDER]["splits"]
            if any(
                len(matched[split]) != outcomes[split]["origin_count"]
                for split in SPLITS
            ):
                raise ValueError("source archive is missing scored origins")
            yield (
                name,
                QuantileGrid(levels),
                sorted(windows, key=lambda cells: cells[0].origin),
            )
    if seen != set(config):
        raise ValueError("source archive is missing a benchmark dataset")
