# Contributing

Forecast Anything makes Timestral usable from any assistant over MCP: connect a CSV, ask for a forecast, and check later whether it was right. Contributions are welcome, from a typo fix to a new connector. This page covers setup, the checks, and the most common extension paths. Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md). Report vulnerabilities privately through [SECURITY](SECURITY.md), never in a public issue.

## Find something to work on

- Issues labelled [`good first issue`](https://github.com/francescogabrieli/forecast_anything/labels/good%20first%20issue) are scoped, with a fixture and acceptance criteria. Comment on the issue before you start, so two people do not do the same work.
- For a larger change, open an issue first and describe the behavior you want. A short discussion saves a rewrite.
- The [generated reference](docs/reference.md) lists what exists today: MCP tools, providers, operators, source kinds and assistant clients. The [capability matrix](docs/capabilities.md) explains the limits of each.

## Set up

You need Python 3.12+ and [uv](https://docs.astral.sh/uv/). From the repository root:

```sh
uv sync --locked --extra dev --extra mcp --extra statistical
```

Routine tests need no model weights, network model calls or private data. To try a real Timestral forecast, see the [README](README.md#try-a-local-timestral-forecast).

## Run the checks

CI runs these on Python 3.12 and 3.14. `scripts/check.sh` runs them all in order (extra arguments go to pytest, for example `scripts/check.sh -k csv`). The individual commands are:

```sh
uv run --locked --extra dev --extra mcp --extra statistical ruff check src tests scripts
uv run --locked --extra dev --extra mcp --extra statistical ruff format --check src tests scripts
uv run --locked --extra dev --extra mcp --extra statistical python scripts/check_python_file_lengths.py
uv run --locked --extra dev --extra mcp --extra statistical python scripts/check_types.py
uv run --locked --extra dev --extra mcp --extra statistical python scripts/export_contracts.py contracts/v1 --check
uv run --locked --extra dev --extra mcp --extra statistical python scripts/export_contracts.py apps/console/src/api --check
uv run --locked --extra dev --extra mcp --extra statistical python scripts/export_reference.py --check
uv run --locked --extra dev --extra mcp --extra statistical pytest -q
```

To run one file or one test, pass its path, and add `-k name_fragment` to select tests by name. Console, browser and demo checks are in [development details](docs/development.md).

## Where things live

| Path | Responsibility |
| --- | --- |
| `src/forecast_anything/graph.py`, `runtime.py` | Validate a forecast graph and run it |
| `src/forecast_anything/connectors/`, `sources/` | Read sources and freeze them into point-in-time snapshots |
| `src/forecast_anything/providers/` | Forecasting models (`ForecastProvider`) |
| `src/forecast_anything/operators/` | Composition of forecasts (`Operator`) |
| `src/forecast_anything/store.py`, `migrations/` | The immutable SQLite ledger |
| `src/forecast_anything/api/` | The local FastAPI service |
| `src/forecast_anything/mcp_adapter/` | The MCP server. It computes nothing and calls the API |
| `src/forecast_anything/mcp_clients.py` | Registration with assistant clients |
| `apps/console/` | The optional React console |

The [architecture overview](docs/implementation/core.md) explains how these fit together.

## Add a source connector

1. Add the transport under `src/forecast_anything/connectors/` and dispatch to it from `sources/profiling.py`.
2. Add the new `kind` to `SourceSpec` in `src/forecast_anything/_contracts/sources.py`.
3. Regenerate the contracts and the reference page (see [Generated files](#generated-files)).
4. Test inspection and ingestion with a small synthetic fixture, including an unresolved mapping, a late revision, missing values, timezone ambiguity, an unavailable source and bounded reads.

Every observation needs an explicit `event_time` and `available_at`. Credentials never appear in locations, profiles, errors or logs. The [connector guide](docs/connectors.md) has the full rules.

## Add an operator

1. Implement `Operator` in `src/forecast_anything/operators/`: `contract()` declares the representations it accepts and returns, and `apply()` computes the result.
2. Register it in `register_builtin_operators()` in `operators/__init__.py`.
3. Test the correct result and lineage, and that incompatible inputs are refused: different units, timestamps or sample groups.

An operator must not do arithmetic on a representation it does not truly support. For example, marginal quantiles cannot be added or turned into joint paths. See [operator semantics](docs/implementation/operators.md).

## Add an assistant client

`forecast-anything setup --client` registers the MCP server. To support a new client, add it to `CLIENTS` in `src/forecast_anything/mcp_clients.py` with a check and a registration step. Never overwrite an existing entry that differs. Test it with the client binary or config file simulated, as `tests/unit/test_mcp_clients.py` does.

## Generated files

Do not edit these by hand:

| File | Regenerate with |
| --- | --- |
| `contracts/v1/*` | `python scripts/export_contracts.py contracts/v1` |
| `apps/console/src/api/*` | `python scripts/export_contracts.py apps/console/src/api` |
| `docs/reference.md` | `python scripts/export_reference.py` |
| `apps/console/src/api/schema.generated.ts` | `npm run generate:types` in `apps/console`, after exporting the console contracts |

Prefix each Python command with `uv run --locked --extra dev --extra mcp --extra statistical`. A change to a contract the console uses also needs the console types regenerated; CI checks them with `npm run check:types`. Keep `uv.lock` and `apps/console/package-lock.json` in sync with any dependency change.

## Things that surprise newcomers

- `SourceSpec.mapping` is a free-form object, so a new mapping key changes no generated contract. A new source `kind` does.
- Some files are close to the 450-line limit (for example `sources/profiling.py`). Move a cohesive helper into its own module before adding code there.
- `check_types.py` passes while reporting existing diagnostics: it fails only when a file has more than its baseline in `config/mypy-baseline.json`. Lower the baseline when you remove diagnostics.

## Rules the code relies on

- `event_time` is what an observation describes, `available_at` is when it became usable. Nothing that was unavailable at `as_of` enters a forecast.
- Issued runs are never rewritten. A correction creates a new record.
- Source text and model output are untrusted. Numerical evidence comes from the runtime, never from model prose.
- Python files under `src/`, `tests/` and `scripts/` stay under 450 lines. Split by responsibility when a file grows.
- A skipped model test is not evidence that a provider works.

## Open a pull request

Describe the behavior before and after, give a minimal reproducer or fixture, list the commands you ran with their results, and name any path you could not test. Update the documentation when observable behavior changes. Keep unrelated refactors in a separate pull request. Write documentation in English.

## Licensing

Project code is under the [Apache License 2.0](LICENSE). By contributing you agree that your contribution is licensed the same way. State the source and license of any external material you add. Dataset and model-weight terms are separate; see [NOTICE](NOTICE).
