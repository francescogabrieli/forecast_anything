# Forecast Accuracy Pipeline Design

## Intent

Improve forecasting accuracy through seasonal statistical models, multi-series evidence, constrained ensemble fitting, probabilistic residual correction, and conformal calibration. Ship the same composition as a selectable product provider and evaluate it only on the frozen validation partition.

## Goals

- Use seasonal ETS, Theta, and AutoARIMA with explicit provider revisions and manifest-declared periods.
- Freeze a new multi-series split before evaluating any provider, and aggregate evidence by domain and horizon.
- Fit ensemble weights causally with nonnegative simplex constraints and finite-sample shrinkage; support per-series and shared-across-series weights.
- Preserve and repair marginal quantiles through ensemble and residual correction.
- Register a selectable `pipeline` provider for API and MCP that composes approved Timestral/statistical members, residual correction, then ACI by default or CQR when configured.
- Provide one deterministic validation ablation command and report its results, coverage, latency, memory, and stability.

## Non-goals

- Scoring, forecasting, downloading, or tuning against the `final` partition.
- Changing `benchmarks/splits/phase0.json` or `benchmarks/splits/historical_targets.json`.
- Requiring private data, model weights, network access, or StatsForecast in routine tests.
- Adding LightGBM unless Ridge is shown insufficient and licensing/CPU behavior is verified; Ridge is the initial shared correction model.
- Editing generated contracts by hand.

## Constraints

- Work starts from updated `origin/main` in `codex/accuracy-pipeline`; the dirty detached checkout stays untouched.
- Python is 3.12+; verify StatsForecast installation and execution on Python 3.12 and 3.14. Pin it in `pyproject.toml`/`uv.lock` as an optional `statistical` extra. If the extra is absent, seasonal providers raise a structured dependency error.
- Keep Python files under `src/`, `tests/`, and `scripts/` at or below 450 lines. Keep raw data, weights, and generated benchmark output in ignored `.local/` paths.
- Require `FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED=1` for 28M and `FORECAST_ANYTHING_TIMESTRAL_123M_WEIGHTS_APPROVED=1` for 123M. An explicit unapproved member selection fails with a structured error.
- Keep the existing runner refusal for `final`. The new split hashes calendars and origin assignments, checks final target timestamps against historical targets, and never reads target values to freeze metadata.
- Preserve causality: member weights, residual labels, and calibration feedback may only use outcomes with `available_at <= origin`.

## Approaches

1. **Pinned StatsForecast extra (selected).** Use StatsForecast's automatic seasonal ETS, Theta, and ARIMA implementations; keep import lazy and the dependency optional so routine/core installs remain small. This trades install size for standard, maintained automatic selection and seasonal handling. The official project documents AICc-based AutoETS/AutoARIMA and publishes Apache-2.0 licensing ([model API](https://nixtlaverse.nixtla.io/statsforecast/src/core/models.html), [license](https://github.com/Nixtla/statsforecast/blob/main/LICENSE)).
2. **NumPy implementations.** Avoid an added dependency, but own numerical search, seasonal tests/decomposition, optimizer edge cases, and cross-version numerical behavior. That is a larger correctness burden for this change.

The user selected approach 1 and requested a fixed version, a separate extra, Python 3.12/3.14 verification (including Numba), and wheel smoke coverage.

## Design

### Seasonal models

Wrap StatsForecast's seasonal AutoETS, AutoTheta, and AutoARIMA models behind existing `ForecastProvider` classes. Read a positive `period` from validated options, use AICc for ETS/ARIMA selection, damp ETS trend, and run Theta with classical seasonal decomposition only when a deterministic seasonal-strength test supports it. Update provider revisions so ledgers and benchmark reports distinguish these implementations from the existing nonseasonal versions.

### Multi-series benchmark

Add a new manifest and split, without changing phase 0 files. Prepare the M5 total and hierarchy from `sales_train_validation.csv`; choose at least 200 M4 Daily training IDs by sorted ID before scoring; include available GIFT-Eval development datasets only, plus active/reactive energy and Wikipedia. Fix origin stride and horizons in the manifest. Freeze hashes and verify historical-target disjointness before invoking providers. Score MASE/sMAPE per domain and WQL/CRPS where quantiles exist. Resample paired series and contiguous origins in bootstrap confidence intervals; aggregate loss by origin for overlap-adjusted DM tests with Holm correction. Capture latency and peak memory.

### Ensemble, residual correction, and calibration

Keep mean/median options. Replace unconstrained stacking with deterministic simplex-constrained regression without a free intercept; shrink both learned stacking and inverse-error weights toward uniform weights as sample support falls. Allow weights to pool all series in the request for shared domain-level fitting or to remain per-series, always by horizon lead. Use the same weights for Vincentized quantiles and repair crossing levels monotonically.

Train one Ridge correction per domain from matured rolling-origin residuals. Features are calendar and history summaries, lagged/rolling residuals, and only covariates whose `available_at <= origin`; M5 price/SNAP features are included only where their approved source data exist. Apply the residual shift to the point/median and every marginal quantile, then repair monotonicity. Build conformal examples from the same causal rolling backtests. Default to ACI with a learning rate chosen on development only; keep CQR configurable as the alternative.

### Product pipeline

Implement a `pipeline` provider which validates component choices, checks Timestral approval gates, issues member forecasts, fits the shared ensemble from mature request-snapshot backtests, applies Ridge correction, and then calibrates the corrected output. The API and MCP continue to carry the selection through `ForecastSelection`; provider-specific option validation returns structured `DomainError`s. If generated schema outputs change, regenerate them with `scripts/export_contracts.py`.

### Validation and delivery

The new `benchmarks.pipeline_ablation` command validates the frozen split before forecasting and scores only exploration/selection. It compares seasonal naive, both Timestral sizes, each seasonal statistical model, ensemble variants, residual-corrected output, and calibrated pipeline. Two runs must have identical split and score projections; timing and memory may differ. Keep outputs in `.local/`, publish validation-only tables in `benchmarks/pipeline.md`, and add reproduction commands to `benchmarks/README.md`. Run the requested tests, lint, format, generated-contract checks, and `scripts/check_release.py`; commit to `codex/accuracy-pipeline` and open a PR to `main`.

## Builder choices

- Pin the latest documented StatsForecast version only after confirming its Numba/Python wheels work on both CI versions.
- Use Ridge only initially; no LightGBM dependency.
- Fix any ACI learning-rate candidate grid and selection rule on development before validation is run.
- If an optional dataset or approved model artifact is absent locally, record it as unavailable and report the affected objective without substituting validation/holdout outcomes.
- Shared live weights/correction pool every series present in the active request snapshot; the benchmark pools every series in that domain. Cross-request persistence is out of scope because the current provider contract receives no durable domain-wide training catalog.
