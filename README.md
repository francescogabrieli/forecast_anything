# Forecast Anything

**Timestral, from your assistant.** Connect a CSV, ask Claude (or another MCP client) for a forecast, and check later whether it was right.

Forecast Anything runs Mistral's [Timestral](docs/implementation/timestral.md) forecasting model locally and exposes it to your assistant over MCP. You talk in plain language; the assistant previews your file, asks what it cannot infer (when each value becomes known, its unit and cadence), and returns a forecast with its uncertainty band and a comparison against a simple baseline. Your data stays on your machine.

### Why not just call Timestral from a script?

A script gives you numbers. This gives you numbers you can check:

- **No look-ahead.** Every observation records when it became available, and a forecast only sees what was known at its cutoff.
- **A record you can revisit.** Every forecast is stored immutably with its inputs, model revision and assumptions, so you can score it later against what actually happened.
- **An honest comparison.** Backtests replay past cutoffs and compare Timestral with a seasonal-naive baseline on the same cells, and the report says when there is not enough evidence.
- **No code.** The assistant assembles the requests; the core validates them and computes every number. Model prose is never used as evidence.

### Measured once, on data no decision had seen

On a [pre-registered, single-use holdout](benchmarks/v1-holdout-protocol.md) of four public domains (M5 retail, household electricity, M4 daily macro series and Wikipedia traffic), the automatic model choice was as accurate as the best single Timestral checkpoint: MASE within 0.1% and CRPS within 0.1% in every domain. On the same origins, Timestral 123M had a lower MASE than the seasonal-naive baseline in all four domains (relative MASE 0.57 to 0.81), and its 80% intervals covered 79–84% of outcomes. These numbers describe those frozen origins only. The full results, including where the classical models came close, are in [the results page](benchmarks/v1-holdout-results.md).

### Quick start

```sh
uv tool install "forecast_anything-0.1.1-py3-none-any.whl[mcp]"
forecast-anything setup --client claude-desktop --prepare-model
```

The package is not on PyPI yet, so the first command installs a wheel from a reviewed build (`uv build` in this checkout makes one). Restart Claude Desktop, put a CSV in the `sources` folder of the workspace that `setup` reports, and ask: *"Forecast the next two weeks of this file and tell me how much to trust it."* `--client` also accepts `claude-code`, `codex`, and `none` (prints a config snippet for any other MCP client). On macOS and Linux, `setup` runs the workspace as a login service. The [installation guide](docs/installation.md) covers checksums, updates, removal and running without a service. The [generated reference](docs/reference.md) lists every tool, provider and operator.

**See it on real data.** Replay a daily retail forecast from a public CSV, and reopen the saved question. [Real-data demo and 30-second video](docs/real-data-demo.md).

## Connect your assistant

The [quickstart](docs/quickstart.md) walks through the guided journey: preview a CSV, confirm when each value becomes known and its unit, forecast, then compare with history. The [MCP guide](docs/implementation/mcp.md) covers other clients and the two tool profiles: the default **essential** profile covers that journey; saved questions, recurring watches and raw evidence reads need `--profile full`.

The [release demo](docs/release-demo.md) reproduces a synthetic CSV, historical Timestral-versus-baseline comparison, saved question, disconnected worker update and change explanation. Its scores do not establish predictive accuracy.

## Try a local Timestral forecast

From this checkout, with Python 3.12+ and [uv](https://docs.astral.sh/uv/) installed:

```sh
uv sync --locked --extra dev --extra mcp
uv run --locked --extra mcp forecast-anything model status
uv run --locked --extra mcp forecast-anything model prepare
mkdir -p .local
uv run --locked --extra mcp forecast-anything run examples/minimal/graph.json --data examples/minimal/observations.csv --as-of 2026-10-24T00:00:00Z --db .local/example.db
```

The default forecasting engine is pinned local **Mistral Timestral**, running on CPU. New workspaces default to 28M and can select 123M at setup. It needs installed model dependencies and prepared weights, but no Mistral API key. `model prepare` installs missing pinned inference code, downloads missing weights and verifies CPU loading. Metadata reads are read-only. Weight licensing is separate from the project's code license; see the [model guide](docs/implementation/timestral.md).

The synthetic example records actual Timestral provenance, point forecasts and marginal quantiles, without claiming general accuracy or joint-event probabilities. Repeating the same request returns its stored run; copy its `run_id` to read it later:

```sh
uv run --locked --extra mcp forecast-anything show RUN_ID --db .local/example.db
```

For the assistant/MCP path, see the [MCP guide](docs/implementation/mcp.md). For the console, local API, worker, installed-wheel path and packaging status, follow the [quickstart](docs/quickstart.md). Source mapping, availability time, timezone, cadence, missing values and units must be explicit before ingestion. The minimal CLI accepts exactly one normalized CSV source; API/library source registration supports CSV and bounded HTTP JSON.

## What works, and what the tests establish

| Path | Implemented behavior | Evidence and limits |
| --- | --- | --- |
| Local model demo | Real pinned Timestral computation, deterministic discovery templates and immutable ledger | Prepared weights required; no remote inference key. Seasonal-naive is the comparison baseline, never a silent substitute. |
| MCP stdio | Typed tools for CSV registration/refresh, candidate and configured forecasts, frozen multi-origin CSV backtests, report/change summaries and single-run evaluation; with `--profile full`, also recurring-question watches and immutable evidence reads | The official Python SDK exercised real Timestral forecasts, backtests, reconnect and replay through the product API and worker. Earlier Desktop acceptance covered source correction, qualification, automatic refresh and textual reports using the historical baseline runtime. The connected Desktop MCP tools have also read the current Timestral capabilities and a stored real Timestral run. |
| Console and API | Source inspection, explicit first forecast and refresh, discoveries, graph/run details, durable events and isolated scenario comparison | Component/API tests and two Playwright journeys against a real local API/worker: first forecast and two-source evaluation/update/scenario. |
| Composition | Aligned sum, cumulative balance and empirical window events | Representation, unit and sample-identity checks; marginal quantiles cannot be converted into joint paths. |
| Timestral | Required pinned local forecasting adapter for point forecasts and marginal quantiles | CPU fp32 parity against the pinned official API passed. Product backtests score point MAE only; the single V1 holdout also measured interval coverage (see above). Weight terms apply separately to each user/deployment. |
| Joint residual trajectories | Experimental shared-origin residual-panel sampling with temporal and cross-series sample identity | Experimental and available for research; calibrated joint forecast probabilities are not yet part of the product. |
| Joint paths from quantiles (experimental) | An optional `joint_paths` option on a forecast node samples joint paths from Timestral's marginal quantiles, with seasonal-naive dependence estimated from the request history | Experimental and not calibrated. Sums across separately sampled nodes are refused. See the [capability matrix](docs/capabilities.md). |

See the [capability matrix](docs/capabilities.md) for precise boundaries and [Timestral status](docs/implementation/timestral.md) for the separate code/weights licenses. Historical replay and synthetic assumptions must remain labeled. Only a backtest bound to a watch’s frozen candidate can qualify it, with positive measured skill on at least 30 evaluated non-overlapping final origins and previously unused windows for the source revision. Generic reports and `summarize_backtest` show the recorded comparison. See the [MCP guide](docs/implementation/mcp.md).

For a service that starts at login on macOS or Linux, see [installation, updates and removal](docs/installation.md). See [public repository readiness](docs/public-repository.md) for the publication checklist.

## Run the local API

Start the API and one worker against the same local SQLite file. Use the same exported environment in both terminals:

```sh
mkdir -p .local
export FORECAST_ANYTHING_WORKSPACE_TOKEN="$(python -c 'import secrets; print(secrets.token_urlsafe(32))')"
export FORECAST_ANYTHING_CONSOLE_ORIGINS="http://127.0.0.1:5173,http://localhost:5173"
uv run --locked --extra mcp forecast-anything serve --db .local/observatory.db
# In a second terminal:
uv run --locked --extra mcp forecast-anything worker --db .local/observatory.db
```

The server defaults to `127.0.0.1:8000`. Except for `/health`, workspace routes, documentation and event streams require `Authorization: Bearer YOUR_TOKEN`. Console tokens stay in browser memory. `FORECAST_ANYTHING_CONSOLE_ORIGINS` is a comma-separated list of exact browser origins; when unset, the CLI enables no cross-origin access. Set the actual console origin, including its port. CORS does not replace authentication.

The supported setup uses one SQLite ledger. Keep it on local disk and run one worker per workspace. This is an initial local deployment, with no multi-host coordination claim. See [API contracts](docs/implementation/api.md) and [security guidance](SECURITY.md) before configuring sources.

## Contribute and verify

Start with [CONTRIBUTING](CONTRIBUTING.md) and the issues labelled [`good first issue`](https://github.com/francescogabrieli/forecast_anything/labels/good%20first%20issue). The [connector guide](docs/connectors.md) and the [architecture overview](docs/implementation/core.md) go deeper. The [roadmap](docs/roadmap.md) describes product priorities.

```sh
uv sync --locked --extra dev --extra mcp
uv run --locked --extra dev --extra mcp ruff check src tests
uv run --locked --extra dev --extra mcp ruff format --check src tests
uv run --locked --extra dev --extra mcp pytest -q
uv run --locked --extra dev --extra mcp python scripts/export_contracts.py contracts/v1 --check
uv build
```

The full check list is in [CONTRIBUTING](CONTRIBUTING.md); console and browser checks are in [development details](docs/development.md). Passing offline tests does not prove live model acceptance.

## License and release status

Project code is available under the [Apache License 2.0](LICENSE). [NOTICE](NOTICE) describes the terms for dependencies, datasets and model weights.

## Required model and historical evidence

Timestral is the default. Configured forecasts can [select a provider using held-out backtest results](docs/implementation/mcp.md#choose-a-provider-using-backtest-evidence). Raw graph submissions and discovery candidates use the default provider policy. Model setup/inference failures remain errors. Old runs/reports stay immutable and readable. Pending baseline-primary jobs fail with `required_provider_migration`; legacy watches pause with an explicit migration reason and require a new Timestral candidate and fresh evidence. See the [Timestral guide](docs/implementation/timestral.md).

See the [Phase 0 benchmark](benchmarks/README.md) for the reproducible development and validation comparison.
