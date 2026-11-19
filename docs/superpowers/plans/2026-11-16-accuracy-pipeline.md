# Forecast Accuracy Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship and validate a deterministic seasonal, multi-series probabilistic forecast pipeline without evaluating the final holdout.

**Architecture:** Add lazy optional StatsForecast adapters, improve ensemble and residual/conformal primitives, compose them behind a provider selected through existing `ForecastSelection`, and build a separate multi-series benchmark harness whose frozen split precedes all scoring.

**Tech Stack:** Python 3.12+, NumPy, optional pinned StatsForecast, Pydantic, pytest, uv, existing local Timestral adapter.

**Spec:** `docs/superpowers/specs/2026-11-16-accuracy-pipeline-design.md`

## Global Constraints

- Start on `codex/accuracy-pipeline` based on updated `origin/main`; do not modify the dirty detached checkout.
- Keep Python files under `src/`, `tests/`, and `scripts/` at or below 450 lines.
- Keep StatsForecast optional and pinned; verify it on Python 3.12 and 3.14, including Numba.
- Keep data, weights, and generated benchmark outputs in ignored `.local/` paths.
- Do not score/forecast/download/use `final`; leave phase0 and historical target files unchanged.
- Require the existing separate 28M and 123M Timestral approval environment variables.
- Do not hand-edit `contracts/v1/*` or `apps/console/src/api/*`; run the export script if contracts change.

## Review Focus

- StatsForecast is not installed: seasonal providers must return a structured dependency error while routine tests and wheel smoke still work.
- A short history or period-one series reaches seasonal AutoETS/Theta/ARIMA: it must fail clearly or use an explicitly revisioned safe path, without NaN output.
- An ensemble member lacks quantiles or has crossing quantiles: output quantiles must remain coherent, aligned, and monotone.
- A residual, price, SNAP, or known-future feature arrives after origin: no training or prediction feature may use it.
- The frozen final origin overlaps any historically evaluated target or is explicitly requested from the runner: freezing must reject overlap and the runner must refuse final before inference.

---

### Task 1: Optional seasonal statistical providers

**Files:**
- Modify: `pyproject.toml`, `uv.lock`
- Modify: `src/forecast_anything/providers/classical.py`
- Create: `src/forecast_anything/providers/classical_statsforecast.py`
- Test: `tests/unit/test_seasonal_classical_providers.py`

**Interfaces:**
- `classical_statsforecast.forecast(model_name: str, values: NDArray[np.float64], horizon: int, period: int) -> NDArray[np.float64]`
- Provider options accept only a positive integer `period`; default to 1 for compatibility.
- Missing optional package raises `DomainError("statistical_dependency_missing", {"extra": "statistical"})`.
- Revisions identify seasonal AICc ETS, seasonal AutoTheta, and seasonal AICc AutoARIMA; legacy current revisions are not reused.

- [ ] Write tests for seasonal synthetic weekly-trend superiority over the nonseasonal references; fixed output/revision; invalid period; and missing-extra error.
- [ ] Run `uv run --locked --extra dev --extra mcp pytest -q tests/unit/test_seasonal_classical_providers.py` and confirm expected failures.
- [ ] Add exact `statsforecast==2.1.1` to optional `statistical`; lazily wrap AutoETS with damped trend/AICc, AutoTheta after a deterministic seasonal-strength check, and seasonal AutoARIMA/AICc.
- [ ] Resolve `uv.lock`; run the focused test with the `statistical` extra, then without it.
- [ ] Verify focused install/forecast smoke on Python 3.12 and 3.14, recording Numba compatibility.

### Task 2: Constrained ensemble fitting and marginal quantiles

**Files:**
- Create: `src/forecast_anything/providers/ensemble_weights.py`
- Modify: `src/forecast_anything/providers/ensemble.py`
- Test: `tests/unit/test_ensemble_weights.py`
- Test: `tests/unit/test_ensemble_quantiles.py`

**Interfaces:**
- `simplex_stacking_weights(predictions, actuals, *, shrinkage) -> NDArray[np.float64]` returns finite nonnegative weights summing to one, with no intercept.
- `weights_for(..., weight_scope: Literal["series", "global"])` pools either the selected series or all request-snapshot series at the same lead.
- Inverse-error weights shrink toward uniform weights as effective sample count falls.

- [ ] Write red tests for simplex constraints, finite small-sample shrinkage, per-series/global pooling, and deterministic repeated fits.
- [ ] Run the two new tests and confirm they fail on the existing unconstrained OLS weights.
- [ ] Implement deterministic projected-gradient simplex regression with sample-proportional ridge shrinkage; keep file sizes below 450 lines.
- [ ] Vincentize common member quantiles with fitted point weights, recenter for point-only members, and repair crossings monotonically.
- [ ] Run both focused tests and `tests/unit/test_ensemble_provider.py`.

### Task 3: Global probabilistic residual correction

**Files:**
- Modify: `src/forecast_anything/evaluation/residual_correction.py`
- Create: `src/forecast_anything/evaluation/residual_features.py`
- Test: `tests/unit/test_residual_quantile_correction.py`
- Test: `tests/unit/test_residual_feature_availability.py`

**Interfaces:**
- `correct_forecast(forecast: ForecastResult, correction: RidgeCorrection, features: Sequence[FeatureVector]) -> ForecastResult` shifts point and every quantile by the same correction, preserving `marginal_quantiles` and repairing crossings.
- `residual_features(..., origin: datetime, known_future: Snapshot | None) -> FeatureVector` includes calendar/history/rolling residual features and admits only covariates with `available_at <= origin`.
- Fitting pools mature development windows across all series in the active domain snapshot.

- [ ] Write tests for point/median shift, all quantiles shifted together, monotonic repair, global feature alignment, and rejecting an unavailable covariate.
- [ ] Run new tests and verify the availability case fails against the current helper when `available_at > origin`.
- [ ] Extend Ridge features/fitting and add the quantile-aware application function; include external fields only after the inclusive availability check.
- [ ] Run focused tests plus `tests/unit/test_residual_correction.py`.

### Task 4: Selectable causal pipeline provider

**Files:**
- Create: `src/forecast_anything/providers/pipeline.py`
- Create: `src/forecast_anything/providers/pipeline_options.py`
- Create: `src/forecast_anything/providers/pipeline_backtest.py`
- Modify: `src/forecast_anything/providers/configuration.py`
- Modify: `src/forecast_anything/mcp_adapter/forecast_tools.py`
- Test: `tests/unit/test_pipeline_provider.py`
- Test: `tests/integration/test_mcp_pipeline_selection.py`
- Test: `tests/integration/test_pipeline_selection_api.py`

**Interfaces:**
- `PipelineOptions` validates `members`, `strategy`, `weight_scope`, `residual_correction`, `calibration`, `aci_gamma`, and training-origin limit; unknown fields are forbidden.
- `ForecastPipelineProvider(members: Mapping[str, ForecastProvider]).forecast(request) -> ForecastResult` runs members, fits from request-snapshot rolling origins, corrects, then calibrates.
- Each historical example is consumed only after its `available_at <= current_origin`; 28M/123M member selection enforces the appropriate approval environment variable.

- [ ] Write tests for valid/invalid component selection, structured approval failures, causal mature-window filtering, corrected-output calibration, and quantile representation.
- [ ] Add MCP/API integration tests proving `ForecastSelection(provider="pipeline", options=...)` routes to the provider and invalid options return structured errors.
- [ ] Implement small option and backtest modules so no new/changed Python file exceeds 450 lines.
- [ ] Compose constrained ensemble, pooled Ridge, and ACI default/CQR alternative; select ACI gamma on exploration only and freeze it before validation.
- [ ] Update MCP tool descriptions, regenerate contract outputs only if their source schema changes, and run the focused tests.

### Task 5: New multi-series preparation and frozen split

**Files:**
- Create: `benchmarks/phase1b-manifest.yaml`
- Create: `benchmarks/phase1b_prepare.py`
- Create: `benchmarks/phase1b_splits.py`
- Create: `benchmarks/splits/phase1b.json` (generated only after preparation)
- Test: `tests/unit/test_phase1b_prepare.py`
- Test: `tests/unit/test_phase1b_splits.py`

**Interfaces:**
- `prepare_phase1b(manifest, source_directory, destination) -> dict` writes long-form series calendars to `.local/phase1b/data`.
- M5 includes total, states, stores, categories, departments, and state×category where present; all sums come only from `sales_train_validation.csv`.
- M4 Daily selection sorts IDs and takes at least 200 training-only series without score filters. GIFT-Eval development groups are used only when their pinned Arrow files exist. Include both existing energy series and Wikipedia.
- `freeze_phase1b(manifest, prepared) -> dict` hashes manifest/calendar/origin assignments and checks all final target timestamps against `historical_targets.json` without reading target values.

- [ ] Write synthetic tests for M5 grouping, deterministic 200-ID selection, GIFT-development-only filtering, stable hashes, historical-target overlap rejection, and zero final-value access.
- [ ] Run new tests and confirm they fail before implementation.
- [ ] Add new prep/freeze modules and a new manifest with domain, period, horizon, stride, and bounds fixed before provider evaluation.
- [ ] Prepare only local/available data; freeze `benchmarks/splits/phase1b.json` before any model command. Do not edit phase0/historical targets.
- [ ] Verify the new split is stable and test that the runner rejects `final` before member invocation.

### Task 6: Multi-series scoring and one-command ablation

**Files:**
- Create: `benchmarks/phase1b_scoring.py`
- Create: `benchmarks/pipeline_ablation.py`
- Create: `tests/unit/test_phase1b_scoring.py`
- Create: `tests/integration/test_pipeline_ablation.py`

**Interfaces:**
- `score_domain(rows) -> dict` aggregates MASE/sMAPE and available pinball/WQL/CRPS by domain and horizon.
- `paired_series_origin_bootstrap(...) -> dict` resamples series and contiguous origins deterministically.
- `diebold_mariano_by_origin(...) -> dict` tests per-origin aggregated losses with overlap correction; `holm_adjust(p_values) -> dict` corrects multiple comparisons.
- CLI accepts only `exploration` or `selection`; no `final` option or final score artifact is produced.

- [ ] Write deterministic scoring tests for multi-series aggregation, two-axis block bootstrap, origin-aggregated DM/Holm, coverage/pinball/WQL/CRPS, and final refusal.
- [ ] Run new tests and confirm expected failures.
- [ ] Implement single-command ablation for seasonal naive, Timestral 28M/123M, each seasonal model, statistical ensemble, Timestral ensemble, residual correction, and calibrated pipeline.
- [ ] Record latency/peak RSS and write outputs only under `.local/phase1b/`.
- [ ] Run the ablation twice on the same frozen validation split and compare score projections for exact stability; do not tune after inspecting validation.

### Task 7: Reproduction docs, release checks, commit, and PR

**Files:**
- Modify: `benchmarks/README.md`
- Create: `benchmarks/pipeline.md`
- No manual edits: `contracts/v1/*`, `apps/console/src/api/*`

- [ ] Add commands for prep, freeze, validation ablation, two-run stability, and optional StatsForecast/model extras.
- [ ] Write validation results by domain/horizon and the objective table; include unavailable datasets/models and deviations plainly. Do not document negative results from earlier phases.
- [ ] Run `uv run --locked --extra dev --extra mcp pytest -q`.
- [ ] Run `uv run --locked --extra dev --extra mcp ruff check src tests benchmarks` and `ruff format --check src tests benchmarks`.
- [ ] Run both requested contract `--check` commands, `uv build`, `scripts/check_release.py`, Python 3.12/3.14 extra smoke, and the 450-line audit.
- [ ] Confirm protected split files are unchanged, no holdout forecast/score/residual/quantile rows exist, inspect `git diff`, commit on `codex/accuracy-pipeline`, and open a PR to `main`.
