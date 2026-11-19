# Phase 1c Residual Scaling and Validation Plan

> **For agentic workers:** This plan is executed natively in the existing worktree. Do not commit, push, or open a PR.

**Goal:** Correct scale-sensitive residual and ensemble fitting, add a development-only correction guard, and evaluate the changes on a newly frozen phase1c split with all pinned GIFT-Eval files.

**Architecture:** Normalize residual labels and target-scale features by the series' seasonal-naive in-sample MAE at each origin; keep the Ridge coefficients in normalized units and scale predictions back before shifting forecasts. Fit coefficients only on development, but expose matured validation residuals to later validation features. Tune ensemble shrinkage and apply the correction gate using development windows only. Build a separate mandatory-GIFT manifest and split with per-partition strides, then run only development and validation.

**Tech Stack:** Python 3.12+, NumPy, StatsForecast 2.1.1 optional extra, PyArrow 26.0.1, `uv`.

**Spec:** User review request dated 2026-11-17, requirements 1–7.

## Global Constraints

- Do not commit, push, or open a PR.
- Do not modify `benchmarks/splits/phase1b.json`, `phase0.json`, or `historical_targets.json`.
- Do not generate forecast, score, residual, or quantile outputs for `final`.
- Keep GIFT data, Timestral weights, and run artifacts under ignored `.local/`.
- Keep touched Python files under `src/`, `tests/`, and `scripts/` at 450 lines or fewer.
- Keep `uv.lock` aligned and generated contracts untouched unless their source contracts change.

## Review Focus

- Mixed series scales must not cause a large-scale series to dominate pooled Ridge or stacking weights; test 50 versus 50,000 scales.
- Validation residuals may enter features only after `available_at <= origin`; coefficients and all tuning remain development-only.
- The residual safety gate uses the latest eligible development window, never validation.
- Per-partition strides must yield the required per-series validation counts and preserve reserved final targets.
- GIFT Arrow preparation must verify pinned hashes while reading only values through the selection cutoff.

---

### Task 1: Scale-normalized causal residual correction

**Files:**
- Modify: `src/forecast_anything/evaluation/residual_correction.py`
- Modify: `src/forecast_anything/evaluation/residual_features.py`
- Modify: `benchmarks/phase1b_pipeline_fit.py`
- Modify: `src/forecast_anything/providers/pipeline_backtest.py`
- Test: residual correction, feature availability, and pipeline provider unit tests.

- [ ] Add failing tests for scale normalization, scaled output shifts, normalized lead, matured validation residual features, and development-only coefficients.
- [ ] Run the focused tests and confirm each fails for its intended assertion.
- [ ] Normalize target errors, level/lag/rolling/residual features by per-origin seasonal-naive MAE; multiply predictions by the same series scale before forecast correction.
- [ ] Include normalized lead and add an origin-causal selection-residual pool for validation feature construction.
- [ ] Re-run focused tests and the relevant provider integration tests.

### Task 2: Development-only residual safety gate and product defaults

**Files:**
- Modify: `benchmarks/phase1b_pipeline_fit.py`
- Modify: `src/forecast_anything/providers/pipeline_options.py`
- Modify: `src/forecast_anything/providers/pipeline.py`
- Modify: `src/forecast_anything/providers/base.py` as needed for supported frequency periods.
- Modify: `benchmarks/phase1b_pipeline.py` and report serialization.
- Test: pipeline options, capability declarations, seasonal-period inference, and residual gate tests.

- [ ] Add failing tests for default-disabled residual correction, hourly/daily/weekly/monthly period inference, marginal-quantile capabilities, and last-development-window MAE gate behavior.
- [ ] Run the focused tests and confirm the intended failures.
- [ ] Implement strict development-only gate selection and record MAE-before, MAE-after, and apply/fallback decision by domain and horizon.
- [ ] Re-run focused tests.

### Task 3: Scale-invariant ensemble weights and development-tuned shrinkage

**Files:**
- Modify: `src/forecast_anything/providers/ensemble_weights.py`
- Modify: `src/forecast_anything/providers/ensemble.py`
- Modify: `src/forecast_anything/providers/pipeline_backtest.py`
- Modify: `benchmarks/phase1b_pipeline_fit.py`
- Test: ensemble weight tests and causal development tuning tests.

- [ ] Add failing scale-invariance and development-only shrinkage selection tests.
- [ ] Normalize prediction/target training cells by the series seasonal-naive MAE before computing Gram matrices.
- [ ] Select shrinkage from a fixed candidate grid on prior matured development windows and apply it to the causal fit.
- [ ] Re-run focused tests and confirm simplex constraints remain true.

### Task 4: Freeze a separate phase1c multi-series split with mandatory GIFT inputs

**Files:**
- Create: `benchmarks/phase1c-manifest.yaml`
- Modify: `benchmarks/phase1b_prepare.py`, `benchmarks/phase1b_gift.py`, `benchmarks/phase1b_splits.py`, `benchmarks/phase1b_data.py` as required.
- Create: `benchmarks/splits/phase1c.json`
- Test: split count/stride tests and GIFT hash/cutoff tests.

- [ ] Add failing tests for distinct exploration/selection strides and required origin counts for M5, energy, Wikipedia, and M4.
- [ ] Configure the validation stride/counts before freezing; reduce exploration origins where needed for runtime.
- [ ] Download all seven pinned GIFT Arrow files to `.local/gift-eval/`, verify every fixed SHA-256, and make them required in phase1c preparation.
- [ ] Prepare calendars without target values, freeze `phase1c.json`, then prepare values only through the latest selection target.
- [ ] Verify the split hash, historical-target exclusion for `final`, per-series validation counts, unchanged phase1b/phase0/historical files, and absence of final labels in prepared output.

### Task 5: Rerun phase1c benchmark and report M5 series effects

**Files:**
- Modify: `benchmarks/README.md`
- Modify: `benchmarks/pipeline.md`
- Modify: `benchmarks/pipeline_ablation.py` only if a generic split/report correction is required.
- Test: phase1c scoring and stability tests.

- [ ] Run the two-repetition development/validation ablation with the approved cached 28M/123M weights; do not forecast `final`.
- [ ] Verify stable raw forecast and score projections, per-domain gate decisions, and zero holdout outputs.
- [ ] Report the requested ablation table and M5 per-series MAE ratios before versus after the guarded correction.
- [ ] Run the full pytest, Ruff, format, generated-contract, file-length, build, and release smoke checks.

## Self-Review

- Spec coverage: all seven requested items map to Tasks 1–5.
- Test order: each behavior change starts with a failing focused test before production changes.
- Scale consistency: residual labels, target-level features, ensemble Gram cells, and output shifts share the same per-series seasonal-naive MAE definition.
- Holdout protection: only exploration and selection forecast jobs are materialized; final remains calendar metadata only.
- Scope: phase1b and historical files are explicitly preserved; all new split artifacts use the `phase1c` name.
