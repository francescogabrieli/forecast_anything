# Phase 1c: seasonal multi-series pipeline

This document records the method of the `phase1c` benchmark and how to reproduce it. Development numbers stay in the local artifacts under `.local/phase1c/` (`report.json` of each run). The single final evaluation is published in [the V1 holdout results](v1-holdout-results.md).

Manifest SHA-256: `716c4754f8133dba7156d15e884cfbacdc76767077013b9b8d461617a8bbb5ef`

Development runs score the exploration and selection partitions. The `final` partition is reserved: development code never forecasts or scores it. Only [the V1 holdout runner](v1-holdout-protocol.md) does, once.

## Validation origins

| Domain | Series | Series-origin pairs | Origins per series | GIFT status |
| --- | ---: | ---: | ---: | --- |
| M5 | 33 | 1716 | 52 | — |
| energy | 2 | 170 | 85 | — |
| Wikipedia | 1 | 52 | 52 | — |
| M4 Daily | 200 | 2400 | 12 | — |
| car_parts_with_missing | 12 | 36 | 3 | indicative |
| hospital | 12 | 36 | 3 | indicative |
| jena_weather | 12 | 36 | 3 | indicative |
| m4_hourly | 12 | 24 | 2 | indicative |
| saugeenday | 1 | 3 | 3 | indicative |
| solar | 12 | 36 | 3 | indicative |
| us_births | 1 | 3 | 3 | indicative |

## Variants and metrics

The benchmark compares seasonal naive, Timestral 28M and 123M, seasonal ETS, Theta and AutoARIMA, the ensembles, the residual-corrected output and the calibrated pipeline.

- **Metrics:** MASE, sMAPE, CRPS, pinball loss, WQL, and coverage at the 50/80/90 levels.
- **Comparisons:** a paired block bootstrap at 95%, and Diebold–Mariano tests with Holm correction.
- **Replication:** two replicas must produce the same projection hash.

Residual correction (ridge, scaled per series) applies only if it passes a development safety gate: at least 5 mature origins, with an improvement on at least 60% of them. Calibration (ACI/CQR per series) applies to the chosen candidate only if it improves that candidate's development CRPS.

## Phase 4: automatic choice among five candidates

`pipeline_auto` chooses among five candidates:

- `timestral_28m`;
- `timestral_123m`;
- the 28M/123M ensemble (`ensemble_timestral_pair`);
- the pipeline with residual correction and calibration on 28M;
- the same pipeline on 123M.

The choice uses development (exploration) origins only. The 123M model takes part only with its weights approval gate.

The benchmark reuses Timestral and seasonal-naive forecasts from the previous checkpoint when the identity matches (source hashes and provider revisions), and recomputes only what changed.

The main domains are retail, energy, macro and web_traffic. The seven GIFT domains are exploratory.

Evaluation criteria:

- the MASE of `pipeline_auto` is no more than 1% worse than the best single Timestral;
- its CRPS is no more than 5% worse;
- the holdout stays at 0/0 forecasts and score rows;
- the replicas are stable.

Numbers stay in the local artifacts (`.local/phase1c/phase4-r1/report.json`).

## Phase 5: choice rule with significance, and covariates

### Choice rule (product and benchmark)

The rule is implemented in `src/forecast_anything/providers/pipeline_selection.py` and shared by `pipeline_auto` and the benchmark (`benchmarks/phase5_auto.py`). The bootstrap is in `src/forecast_anything/evaluation/paired_bootstrap.py`, the same for product and benchmark.

- **Level 1:** `timestral_28m` and `timestral_123m`. The lower development scaled MAE wins, without a test.
- **Level 2:** the 28M/123M ensemble and the covariate variants (calendar in the product; `cov_v2` in the benchmark).
- **Level 3:** the pipeline on 28M and the pipeline on 123M.
- **Replacement:** a higher-level candidate replaces the current choice only if the lower 95% bound of the paired block bootstrap of the relative MASE improvement is > 0. The bootstrap uses exploration origins, fixed seed 20261119, and blocks of length ceil(horizon/stride).
- **CRPS guard:** if both candidates have quantiles, the challenger's raw development CRPS must not exceed the incumbent's by more than 0.5%.
  - Raw CRPS is compared because calibration is tuned only for some candidates. Comparing a calibrated CRPS with a raw one would favour the calibrated candidates.
  - Calibration applies to the chosen candidate only if it improves that candidate's development CRPS.
- **Minimum evidence:** with fewer than 8 development origins, nothing replaces level 1.

The rule was fixed on 2026-11-19, after the Phase 4 validation, with the holdout intact.

Tests:

- `tests/unit/test_pipeline_selection.py`: noise, a stable improvement, fewer than 8 origins, 28M against 123M, and the CRPS tolerance.
- `tests/unit/test_phase5_benchmark.py`: no leakage from selection origins, covariate coverage, and the acceptance criterion.

### Calendar covariates

**Product.** `evaluation/calendar_covariates.py` generates deterministic calendar channels:

- day of week and yearly seasonality, as sin/cos;
- hour of day, for hourly frequencies;
- holidays from `holiday_calendar` (`"none"`, `"US"` or `"FR"`).

`evaluation/holidays.py` holds the US and FR holidays; Easter uses the Meeus/Jones/Butcher algorithm.

The `calendar_covariates` option defaults to `"off"`. With `"auto"`, the calendar candidate enters the choice at level 2, and wins only by passing the rule. The wrapper is `providers/calendar_member.py`.

**Benchmark.** `benchmarks/phase5_covariates.py` builds three levels per domain:

- `nocov` uses no covariates;
- `cov_v1` uses the existing covariates: SNAP and completed-week prices on M5;
- `cov_v2` adds the calendar:
  - retail: M5 events;
  - energy: hour of day, day of week, seasonality and FR holidays;
  - Wikipedia: day of week, seasonality and year end.

Every covariate observation has `available_at` equal to the origin, and the covariates cover history plus horizon.

### Identity and declared equivalence

The Phase 5 checkpoint reuses Phase 4 forecasts only if the identity matches. `benchmarks/phase5_equivalence.py` accepts one declared difference: `classical_statsforecast.py` between commits 8fb8a61 and 6882281, where only a type annotation for mypy changes.

The equivalence holds only for that exact hash pair, and only after a replay on HEAD reproduces bit for bit the points and quantiles of ETS, Theta and AutoARIMA. The replay runs on a deterministic sample of jobs, including jobs with a long seasonal period. Any other hash difference blocks reuse. The equivalence and the replay are recorded in the checkpoint identity.

### Evaluation

For each main domain, and for 28M and 123M, the benchmark compares `nocov`, `cov_v1` and `cov_v2` on MASE, sMAPE, CRPS and coverage at 50/80/90.

- Comparisons use the 95% paired block bootstrap and Diebold–Mariano with Holm correction.
- Two post-processing replicas must have the same projection hash.

Numbers stay in the local artifacts (`.local/phase1c/phase5-r1/report.json`).

## Phase 6: stability of the choice, and reliability

Phase 6 changes only the choice rule. It introduces no models and retrains nothing: it reuses the Phase 5 checkpoint forecasts and reruns post-processing.

The principle is that a higher-level candidate must win consistently over time, not only on average. The rule is the same for every domain and for the product.

### Stability rule

The rule is implemented in `src/forecast_anything/providers/pipeline_selection.py` and shared by `pipeline_auto` and the benchmark.

**Blocks.** The exploration origins are the union of the candidates' origins, in chronological order. They are split into K = 3 consecutive blocks whose sizes differ by at most one origin; the older blocks receive the extra origin.

**Applicability.** Replacement beyond level 1 needs at least 8 origins in total and at least 4 per block. Below these thresholds level 1 stays, as in Phase 5.

**Replacement.** A higher-level challenger replaces the current choice only if all of these hold:

- (a) the lower 95% bound of the paired block bootstrap, on exploration origins, of the relative MASE improvement is > 0 (the Phase 5 rule);
- (b) the mean relative MASE improvement is > 0 in each of the three blocks;
- (c) the lower 95% bound of the same bootstrap, computed on the most recent block alone, is ≥ −0.5%. This is the same materiality tolerance already used for CRPS;
- (d) the Phase 5 raw CRPS guard still holds.

When in doubt, the simpler candidate stays. The bootstrap is the shared one, with a fixed seed and blocks of length ceil(horizon/stride). The decision record reports, for each challenger, the mean improvement in each block, the lower bound on the recent block and the reason for the outcome.

### Reliability indicator

The indicator uses exploration origins only, and has three levels:

- **`low`:**
  - fewer than 8 development origins; or
  - no alternative candidate to compare; or
  - the chosen candidate has the lowest mean loss in no block.
- **`high`:** all of these hold:
  - at least 12 development origins;
  - the chosen candidate has the lowest mean loss in all three blocks, comparing only series-origin pairs common to every candidate;
  - the lower 95% bootstrap bound of its relative improvement over the runner-up, the best development MAE among the other candidates, is > 0.
- **`medium`:** otherwise.

The level is recorded in the decision record, in the forecast assumptions and in the result presentation. It does not depend on actual values at selection origins or on the validation.

### Verification and reproduction

**Synthetic tests:**

- a candidate that wins on average but loses in the recent block is not chosen;
- one that wins in every block is chosen;
- with fewer than 4 origins per block, level 1 stays;
- changing the values at selection origins changes neither the choice nor the indicator;
- the indicator takes its three values in the expected cases.

**Criterion.** The MASE of the automatic choice must be at most 1.01, and its CRPS at most 1.05, relative to the best single Timestral, on retail, energy, macro and web_traffic. The GIFT domains are exploratory. The holdout stays at 0/0, and two replicas must have the same projection hash.

**Reproduction.** Post-processing can be rerun from the Phase 5 checkpoint, without models:

```sh
python -m benchmarks.pipeline_ablation --replicate 1 --manifest benchmarks/phase1c-manifest.yaml --prepared .local/phase1c/data --split-file benchmarks/splits/phase1c.json --reuse-artifacts .local/phase1c/phase5-r1/forecast_artifacts.jsonl --output .local/phase1c/phase6-r1
```

The rule was fixed on 2026-11-20 at 21:56 (CET), after the Phase 5 validation and before the Phase 6 post-processing. Its definitive test was the final holdout, evaluated once under [the V1 protocol](v1-holdout-protocol.md).

## Phase 7: composite uncertainty with joint paths

Goal: answer composite questions from the marginal quantiles of `timestral_123m`, without loading the model. Examples are totals over a horizon, sums across series, and events within a window.

The model on its own gives quantiles for each single point, and does not say how to combine them. Joint paths are the form that makes combination possible.

### Joint path generator

- **Marginals:**
  - For each cell (series, instant), the quantile function is the linear interpolation over the model's 21 levels 0.01…0.99, made monotone with a cumulative maximum.
  - Tails are not extrapolated: the sampling level is limited to [0.01, 0.99], and values outside it are held at the 0.01 or 0.99 quantile.
  - Reason: extrapolation would invent unobserved tails. Clamping keeps them conservative and the same for every method compared.
- **Samples:** N = 1000 in the benchmark. In the product the default is 1000 and the maximum 10000.
- **Seed:** a benchmark constant, derived deterministically for each evaluation unit. In the product the seed is a declared option.
- **Candidates** (exactly three):
  - **C1:** Schaake with Timestral error panels (observed − median) from earlier origins that are already mature, meaning all their actual values are available (`available_at`) by the current origin.
  - **C2:** a Gaussian copula with rank correlation estimated from seasonal-naive error panels over the full history.
    - The lag for horizon h is period × ⌈h/period⌉, relative to the origin.
    - The rank correlation is shrunk, R_s = 0.5·R + 0.5·I, then repaired to a positive-definite matrix (eigenvalues ≥ 10⁻⁶, unit diagonal).
  - **C3:** Schaake with the same panels as C2.
- **Schaake:** for cell d, r_{k,d} is the rank of panel k among the K panels (1…K).
  - Sample i uses panel k(i) = i mod K and u_{i,d} = (r_{k(i),d} − 1 + U_{i,d}) / K, with U uniform, independent and seeded.
  - The value is x_{i,d} = Q_d(u_{i,d}).
- **Minimum support:** at least 20 mature panels per group of cells. Below the minimum the error is `insufficient_joint_support`; there is no silent fallback to independence.
- **Identity:**
  - `sample_group_id` binds the method, the base forecast, the support digest, `as_of`, the seed and the number of samples.
  - The assumptions record the method, the number of panels and the fact that the marginals come from Timestral.

### Quantity and candidate per domain (benchmark)

**Primary quantity**, with one unit = group × origin:

- retail: the 28-day total of the 10 stores, summed across series and time;
- energy: the 24-hour total per series;
- macro: the 14-day total per series;
- web_traffic: the 7-day total.

**Secondary event** (`any_exceed`): the window maximum exceeds a threshold (strict comparison).

- The threshold is the 75th percentile of the window maxima of the exploration units, with linear interpolation.
- On retail the event is on the daily total of the 10 stores.

**Compared CRPS.** The sample CRPS divided by the series' history scale (`history_scale`; for retail, the sum of the 10 stores' scales). The raw CRPS is reported for information.

**JOINT candidate per domain.**

- Among C1, C2 and C3, the one with the lowest mean scaled CRPS on the common exploration origins wins. Ties go to the simpler candidate, in the order C2, C3, C1.
- A candidate is eligible if it has support in at least half of the exploration units.
- The common origins are the units where every eligible candidate has support; at least 8 common units are needed.

**Baselines**, all with the same marginals as `timestral_123m`:

- **B1, sum of quantiles:** comonotone samples, x_{i,d} = Q_d((i + 0.5)/N), summed;
- **B2, independence:** independent samples per cell, with the same N and seed;
- **B3, sum of medians:** a deterministic point; its CRPS is the absolute error, and its event probability is 0 or 1.

### Validation and metrics

- **Evaluated set:** the selection units where the chosen JOINT has support. Every method is evaluated on this same set, and the number of units is reported.
- **Metrics:**
  - the sample CRPS of the primary quantity;
  - empirical coverage of the 50, 80 and 90% central intervals, with a 95% Wilson binomial interval and the count;
  - the Brier score of the event (sample probability);
  - the Brier score of the historical frequency, as a descriptive reference.
- **Comparisons:**
  - a paired block bootstrap per unit on the relative improvement of JOINT's scaled CRPS over B1, B2 and B3, with a fixed seed and blocks of length ceil(horizon/stride);
  - Diebold–Mariano with Newey–West correction on the mean losses per origin, and Holm correction over the three comparisons per domain.

### V2 criterion

A domain passes if, on the primary quantity:

- (a) JOINT's scaled CRPS is better than B1, B2 and B3, with a lower 95% bound of the relative bootstrap > 0 for each;
- (b) the coverage of JOINT's 80% interval is between 77% and 83%.

V2 is reached if at least three of the four main domains pass. The Brier score is secondary and does not count for V2. The GIFT domains do not take part.

### Product: the `joint_paths` option of a forecast node

- **Request.** A `forecast` node asks for joint paths with `options.joint_paths = {method, samples, seed, seasonal_period}`. Without this option the node exposes only `point` and `marginal_quantiles`, as before.
- **Options.**
  - `method` is `seasonal_naive_gaussian_copula` (C2) or `seasonal_naive_schaake` (C3).
  - C1 is not offered in the product, because it needs past forecasts.
  - `samples` ranges from 1 to 10000, with default 1000.
  - `seed` and `seasonal_period` are required.
- **Computation.** The base provider supplies the marginal quantiles. The runtime turns them into joint paths with the same panel logic as the benchmark, on the snapshot history available at the origin (the last observed instant).
- **Identity.** The result carries a `sample_group_id` binding the method, base forecast, support, origin, seed and number of samples.
- **Operators.** `any_exceed` and `sum_aligned` accept these paths unchanged, provided the inputs share the group.
- **Presentation.** The result presentation states the method and number of samples only when the result is joint.

### Declared limits

- C2 and C3 panels come from the full history. This was changed on 2026-11-21 at 10:10:21 CET, after counting panels and before any validation run (see "Pre-registration change" below). The `series_context` window in the artifacts is too short for the required support.
- In the product, C1 is not available, because the request holds no past forecasts. The product uses C2 or C3, with panels from the snapshot history.
- A sum across distinct nodes needs a common joint group. The graph refuses it today with `incompatible_samples`: cross-series dependence lives within one node.

### Pre-registration change (2026-11-21 at 10:10:21 CET)

**Reason.** The artifacts' `series_context` holds only 28 observations per series and origin. Counting panels showed that C2 and C3 support was insufficient on domains with few exploration origins. The change was fixed before any validation run, and no validation metric was read to fix it.

**Changes:**

- C2 and C3 panels come from the full history of the prepared data (`.local/phase1c/data/<dataset>.csv`), using only observations with `available_at` ≤ the current origin. A panel uses only values already available at the origin and at its maturity.
- The step between historical panels is one frequency unit (one day, or one hour for energy). Panels overlap, because the horizon is longer than the step.
- A panel is usable only if all its values are observed. There is no imputation.
- At most the 365 most recent usable panels are used, the same cap for every domain. Distant history is less representative (non-stationary) and its cost grows with history; the cap was not chosen from results.
- The product uses the same logic, with panels from the snapshot history available at `as_of`.

**Unchanged:**

- MIN_PANELS = 20, the eligibility rule (support in at least half of the exploration units) and every other rule.
- C1 (Timestral panels) is still built from the artifacts. Where it has no exploration support it is not eligible, and that is reported.

**Declaration.** During the smoke test, before this change, metrics were printed for 30 selection units of one domain (web_traffic), on a subset. Those metrics were not used for the change; its reason is the panel count.

### Verification and reproduction

**Synthetic tests:**

- marginals are reproduced within Monte Carlo error;
- with known positive dependence, JOINT improves on B2; with no dependence, JOINT ≈ B2;
- values not yet mature do not leak;
- insufficient support raises an explicit error;
- C2 and B2 are deterministic with respect to the seed, the input order and the sample prefix.

**Reproduction.** Post-processing can be rerun from the Phase 5 artifacts, without models:

```sh
python -m benchmarks.phase7_joint --artifacts .local/phase1c/phase5-r1/forecast_artifacts.jsonl --data-dir .local/phase1c/data --output .local/phase1c/phase7-r1
```

The method was fixed on 2026-11-21 at 09:58:18 CET, and the panel change on 2026-11-21 at 10:10:21 CET, both before the validation run.

## Phase 7b: Timestral error panels for candidate C1 (adaptive analysis)

This phase was decided **after** seeing the Phase 7 validation. It is an adaptive analysis, declared as such.

**Motivation.** In Phase 7, C1 was not eligible on retail, energy and macro, because the artifacts did not contain enough past origins. C2 and C3 estimate dependence from seasonal-naive errors. The hypothesis is that the dependence of Timestral's errors differs from that of seasonal naive. This phase changes only the source of the C1 panels; everything else in the Phase 7 protocol stays identical.

**Historical origins.**

- Taken for each dataset of the four main domains (`m5_hierarchy`, `m4_daily`, `energy_active`, `energy_reactive`, `wikipedia`) and each calendar group.
- One origin every `selection_stride` of the manifest: 7, 7, 24, 24 and 14 steps.
- The first origin has at least `min_history` observations, with no missing values, in the full history.
- The last origin's last target is ≤ the series' `selection_end`, taken as the minimum within the group. No target falls in the final partition.

**Batch.** The series of a calendar group that are valid at the origin under the Phase 1c rule: full history without missing values, at least `min_history` observations and no missing targets. The batch is therefore the Phase 1c one when the series coincide, and this is verified.

**Forecasts.**

- `timestral_123m`, with the same configuration as Phase 7: the provider from the Phase 1c `_providers()` (checkpoint `5a147287…`, CPU fp32, 4 threads, 21 levels).
- Requests are built with `request_for` and `_member_request`, with empty options.
- For retail (`m5_hierarchy`), the Phase 5 `timestral_123m` member is the cov_v1 variant, which receives known-future covariates (calendar, SNAP and prices) from `M5FeatureContext`. The 7b requests for that domain replicate them with the same context.
- The identity is verified before the run: the provider revision must match the `provider_revision` of the Phase 5 artifacts.

**Pre-registration correction**, fixed on 2026-11-21 at 10:47:17 CET, before the new run.

- The earlier text said "no covariates" for every domain, but retail uses known-future covariates in the Phase 5 member.
- The match check on a sample, run before any metric, found differences on retail and an exact match on m4. Energy and web were not yet in the sample at that point, and are verified on the full checkpoint.
- The aborted run with the wrong configuration is kept in `checkpoint-aborted-no-m5-covariates.jsonl` and is not used.

**C1 panel** for historical origin `s` and series `x`: the error `e_{s,h} = observed − median (quantile 0.5)` for h = 1…H.

- It is used only if every cell is observed; there is no imputation.
- For retail the group is the Phase 7 one: the 10 stores over 28 days.

**Eligibility** for an evaluated origin `t`: a panel `s` is eligible only if `s < t` and all its targets have `available_at ≤ t`. The 365 most recent eligible panels are used, as for C2 and C3.

**Match with the Phase 5 artifacts.** At common origins (same group and same origin), the 0.5 quantile must match within a relative tolerance of 10⁻⁶. If it does not, the run stops and the differences are reported.

**Unchanged:**

- MIN_PANELS = 20;
- the eligibility rule: at least half of the exploration units, and at least 8 common units;
- the choice rule: on exploration origins only, by minimum mean scaled CRPS, with ties in the order C2, C3, C1;
- the primary and secondary quantities, the event thresholds, and the baselines B1, B2 and B3;
- the metrics, the bootstrap, Holm, the seed, N = 1000 and the V2 criterion.

If C1 still has no support in a domain, it is not eligible, and this is reported.

**Cost.** Estimated before the run from the `run-01/performance.json` latencies, and reported in the local report. The stopping threshold was 4 hours.

**Resumability.** An append-only checkpoint in `.local/phase1c/phase7b-panels/`, with the input identity in its header. On resume, the identity and the absence of duplicates are verified.

**Reproduction.** First run `python -m benchmarks.phase7b_panels --output .local/phase1c/phase7b-panels`, with the Timestral approvals and the `timestral` extra. Then run:

```sh
python -m benchmarks.phase7_joint --artifacts .local/phase1c/phase5-r1/forecast_artifacts.jsonl --data-dir .local/phase1c/data --timestral-panels .local/phase1c/phase7b-panels --output .local/phase1c/phase7b-r1
```

This pre-registration was fixed on 2026-11-21 at 10:40:12 CET, after the Phase 7 validation and before any model call for this phase.

## Reproduction

Commands and dependencies are in the [benchmark README](README.md#phase-1c--seasonal-multi-series-pipeline). The runner is `benchmarks.pipeline_ablation`; artifacts and data are in `.local/phase1c/`.
