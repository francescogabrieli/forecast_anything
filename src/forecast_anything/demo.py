"""``forecast-anything demo``: one honest backtest of a public series, no setup.

The run is in-process against a throwaway ledger and uses the same planning,
runner, coverage and presentation code as the product's public-series backtests.
Its only inputs are the public connector's daily series and the pinned Timestral
28M model, which must already be prepared. Nothing is downloaded silently.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import time
import webbrowser
from argparse import Namespace
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from .backtesting.contracts import OriginOutcome
from .backtesting.coverage import (
    forecast_origins,
    interval_coverage_by_partition,
    scored_cells_reader,
)
from .backtesting.planning import prepare_backtest
from .backtesting.runner import execute_backtest
from .backtesting.store import BacktestStore
from .connectors.public import load_public_series, public_source_spec
from .contracts import (
    BacktestForecastOrigin,
    BacktestSettings,
    DomainError,
    ForecastSelection,
    PublicSourceRequest,
    SourceSpec,
)
from .demo_receipt import VIEW_PATH, receipt_document, static_payload, terminal_receipt
from .downloads import downloads_folder, write_exclusive
from .presentations import present_backtest, summarize_backtest_records
from .presentations.backtest import BacktestPresentation
from .providers.base import ForecastProvider
from .providers.baseline import SeasonalNaiveProvider
from .providers.configuration import DEFAULT_TIMESTRAL_MODEL, pinned_timestral_provider
from .providers.timestral import TimestralProvider
from .runtime import Runtime
from .sources.catalog import SourceRevision, source_revision
from .sources.profiling import _observations_from_rows
from .sources.reading import source_assumptions
from .store import Ledger

# The pre-registered public-series protocol (scripts/public_demo_series.py): the
# selected model against a weekly seasonal comparator, seven-day horizon, and
# the most origins per partition that the contract allows.
MODEL = "timestral"
BASELINE = "seasonal_naive"
HORIZON = 7
BASELINE_PERIOD = 7
MAX_ORIGINS = 50
PROGRESS_EVERY = 25
DEFAULT_SOURCE, DEFAULT_TARGET = "npm", "vite"

ConnectorProvider = Literal["npm_downloads", "pypi_downloads", "wikipedia_pageviews"]

# source -> (connector provider, noun for progress lines, expected target form)
SOURCES: dict[str, tuple[ConnectorProvider, str, str]] = {
    "npm": (
        "npm_downloads",
        "npm downloads",
        "an npm package name such as vite or @vue/cli",
    ),
    "pypi": (
        "pypi_downloads",
        "PyPI downloads",
        "a PyPI project name such as requests",
    ),
    "wikipedia": (
        "wikipedia_pageviews",
        "Wikipedia pageviews",
        "a Wikipedia article as language:Title, such as en:Christmas",
    ),
}


class DemoError(Exception):
    """A message for the person running the demo; never a traceback."""


@dataclass(frozen=True)
class DemoTarget:
    source: str
    name: str
    slug: str
    spec: SourceSpec

    @property
    def label(self) -> str:
        return f"{SOURCES[self.source][1].lower()} of {self.name}"

    @property
    def stem(self) -> str:
        return f"forecast-anything-demo-{self.slug}"


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:64]


def demo_target(source: str | None, value: str | None) -> DemoTarget:
    """Validate one demo target with the connector's own rules; no network is read."""
    if source is None:
        source, value = DEFAULT_SOURCE, DEFAULT_TARGET
    provider, _, expected = SOURCES[source]
    try:
        probe = public_source_spec(
            PublicSourceRequest(source_id="demo", provider=provider, target=value or "")
        )
    except (DomainError, ValueError):
        raise DemoError(f"{value!r} is not {expected}.") from None
    # The connector's normalised name names the series, its receipt and its file.
    name = json.loads(probe.location)["target"]
    slug = _slug(f"{source}-{name}")
    spec = public_source_spec(
        PublicSourceRequest(source_id=slug, provider=provider, target=name)
    )
    return DemoTarget(source=source, name=name, slug=slug, spec=spec)


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _ready_model() -> TimestralProvider:
    """The pinned 28M model, only when it is already cached; never prepared here."""
    model = pinned_timestral_provider(DEFAULT_TIMESTRAL_MODEL)
    status = model.check_model()
    if status["status"] not in {"cached", "loaded"}:
        raise DemoError(
            f"the pinned Timestral 28M model is not ready (status: {status['status']}).\n"
            "Prepare it once, then run the demo again. This installs the pinned model code\n"
            "and downloads the weights from Hugging Face:\n"
            "  forecast-anything model prepare\n"
            f"Weights license: {status['weights_license']} (see forecast-anything model status)."
        )
    try:
        model.verify_cached_model()
    except DomainError as error:
        raise DemoError(
            f"the cached Timestral 28M model could not be loaded ({error.code}). "
            "Run forecast-anything model prepare, then the demo again."
        ) from None
    return model


def _all_origins(store: BacktestStore, backtest_id: str) -> tuple[OriginOutcome, ...]:
    origins: list[OriginOutcome] = []
    offset = 0
    while True:
        page = store.list_origins(backtest_id, offset=offset, limit=50)
        origins.extend(page.origins)
        if page.next_offset is None:
            return tuple(origins)
        offset = page.next_offset


def _final_forecast_origins(
    ledger: Ledger, store: BacktestStore, backtest_id: str
) -> tuple[BacktestForecastOrigin, ...]:
    """Every evaluated final-partition origin, paged the way the view reads them."""
    reader = scored_cells_reader(ledger, store.get_report(backtest_id))
    final = tuple(
        origin
        for origin in _all_origins(store, backtest_id)
        if origin.status == "evaluated" and origin.partition == "final"
    )
    pages: list[BacktestForecastOrigin] = []
    offset: int | None = 0
    while offset is not None:
        page, offset = forecast_origins(
            final, offset=offset, limit=10, cells_for=reader
        )
        pages.extend(page)
    return tuple(pages)


def _progress(done: int, total: int) -> None:
    if done % PROGRESS_EVERY == 0 or done == total:
        _say(f"  {done} of {total} origins")


def _fetch(target: DemoTarget) -> list[dict[str, Any]]:
    _say(f"fetching {target.label}...")
    try:
        rows = list(load_public_series(target.spec))
    except DomainError as error:
        reason = error.details.get("reason", error.code)
        raise DemoError(f"could not fetch {target.label}: {reason}.") from None
    if not rows:
        raise DemoError(f"the provider returned no daily values for {target.label}.")
    _say(f"  {len(rows)} daily values, {rows[0]['date']} to {rows[-1]['date']} (UTC)")
    return rows


def _backtest(
    target: DemoTarget, model: ForecastProvider, rows: list[dict[str, Any]]
) -> tuple[BacktestPresentation, tuple[BacktestForecastOrigin, ...]]:
    """Run the product's backtest on the fetched rows; return the receipt data."""
    spec = target.spec
    assumptions = source_assumptions(spec, rows)
    observations = _observations_from_rows(spec, rows)
    revision = SourceRevision(
        revision=source_revision(spec, assumptions), spec=spec, assumptions=assumptions
    )
    providers: dict[str, ForecastProvider] = {
        MODEL: model,
        BASELINE: SeasonalNaiveProvider(1),
    }
    selection = ForecastSelection(
        provider=MODEL, horizon=HORIZON, options={}, baseline_period=BASELINE_PERIOD
    )
    plan = prepare_backtest(
        "demo",
        revision,
        observations,
        selection,
        BacktestSettings(max_origins_per_partition=MAX_ORIGINS),
        datetime.now(UTC),
        provider_contracts={
            name: providers[name].capabilities() for name in (MODEL, BASELINE)
        },
    )
    with tempfile.TemporaryDirectory(prefix="forecast-anything-demo-") as scratch:
        ledger = Ledger(Path(scratch) / "demo.sqlite")
        runtime = Runtime(ledger, providers, {}, lambda: datetime.now(UTC))
        store = BacktestStore(ledger)
        _say(f"backtesting {len(plan.origins)} origins...")
        report = execute_backtest(
            runtime, store, plan, lease_guard=None, on_origin=_progress
        )
        origins = _all_origins(store, plan.backtest_id)
        reader = scored_cells_reader(ledger, report)
        cells = {
            origin.ordinal: reader(origin)
            for origin in origins
            if origin.status == "evaluated"
        }
        coverage = interval_coverage_by_partition(origins, cells)
        presentation = present_backtest(
            summarize_backtest_records(report, origins, interval_coverage=coverage)
        )
        final = _final_forecast_origins(ledger, store, plan.backtest_id)
    return presentation, final


def _demo(target: DemoTarget, model: ForecastProvider, *, open_browser: bool) -> int:
    started = time.monotonic()
    rows = _fetch(target)
    presentation, final = _backtest(target, model, rows)
    folder, _ = downloads_folder()
    html = receipt_document(
        VIEW_PATH.read_text(encoding="utf-8"), static_payload(presentation, final)
    )
    name = write_exclusive(folder, target.stem, ".html", html.encode("utf-8"))
    path = folder / name
    print(
        terminal_receipt(
            f"Forecast Anything demo: {target.label}",
            presentation,
            data_line=f"{len(rows)} daily values, {rows[0]['date']} to {rows[-1]['date']} (UTC)",
            receipt_path=str(path),
            color=sys.stdout.isatty() and "NO_COLOR" not in os.environ,
        ),
        end="",
    )
    _say(f"done in {time.monotonic() - started:.0f} s")
    if open_browser:
        webbrowser.open(path.as_uri())
    return 0


def run_demo(args: Namespace) -> int:
    """Entry point for ``forecast-anything demo``; returns the process exit code."""
    try:
        target = demo_target(args.demo_source, args.target)
    except DemoError as error:
        print(f"forecast-anything demo: {error}", file=sys.stderr)
        return 2
    try:
        return _demo(target, _ready_model(), open_browser=args.open)
    except DemoError as error:
        print(f"forecast-anything demo: {error}", file=sys.stderr)
        return 1
    except DomainError as error:
        print(f"forecast-anything demo: {error.code}", file=sys.stderr)
        return 1
    except OSError as error:
        print(
            f"forecast-anything demo: the receipt could not be written: {error}",
            file=sys.stderr,
        )
        return 1
