"""Score only the periods a forecast could still predict when it was issued."""

from datetime import UTC, datetime, timedelta

from ..contracts import ForecastResult, RunRecord


def _columns(matrix, columns):
    return tuple(tuple(row[column] for column in columns) for row in matrix)


def _trim(result: ForecastResult, start: datetime, end: datetime) -> ForecastResult:
    columns = tuple(
        index for index, stamp in enumerate(result.timestamps) if start <= stamp <= end
    )
    if len(columns) == len(result.timestamps):
        return result
    return ForecastResult(
        provider_id=result.provider_id,
        provider_revision=result.provider_revision,
        series_ids=result.series_ids,
        timestamps=tuple(result.timestamps[column] for column in columns),
        units=result.units,
        point=None if result.point is None else _columns(result.point, columns),
        quantiles=None
        if result.quantiles is None
        else {
            label: _columns(matrix, columns)
            for label, matrix in result.quantiles.items()
        },
        paths=None
        if result.paths is None
        else tuple(_columns(path, columns) for path in result.paths),
        sample_group_id=result.sample_group_id,
        assumptions=result.assumptions,
    )


def scored_run(run: RunRecord, start: datetime, end: datetime) -> RunRecord:
    """Return the run as scored: each forecast keeps only targets in [start, end].

    The stored run is not modified; skipped periods stay recorded in the ledger
    but are never compared with actuals. A run whose forecasts already lie inside
    the window is returned unchanged, so complete-horizon evidence is identical.
    """
    trimmed = {
        node_id: _trim(result, start, end) for node_id, result in run.results.items()
    }
    if all(trimmed[node_id] is run.results[node_id] for node_id in trimmed):
        return run
    return run.model_copy(update={"results": trimmed})


def unstarted_run(run: RunRecord) -> RunRecord:
    """Return the run as scored later: only periods that start after its as_of.

    A forecast from a source published after each period closes also covers
    periods that had already started when it was issued. They stay in the
    stored run and are flagged in its presentation, but scoring them would
    credit the forecast with time it did not have. Runs without such periods are
    returned unchanged.
    """
    start = run.as_of.astimezone(UTC) + timedelta(microseconds=1)
    return scored_run(run, start, datetime.max.replace(tzinfo=UTC))
