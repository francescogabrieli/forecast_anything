# Phase 3 — Quantile calibration

The experiment calibrates the 21 original marginal quantiles of **Timestral
28M**, checkpoint `49b26409ac87b5935539a5d8ffe7f397b720db47`, with code
revision `a534bdbd244d64f3d9d743f46c7bf6fc330ed4ff`. Each comparison uses the
same 5,835 scored validation origins (120,592 forecast–outcome cells) across
eight series in four domains. Timestral 123M is outside this comparison.
Seasonal naive, the statistical ensemble variants evaluated in Phase 1,
and the Phase 2 ridge provide no quantiles for this experiment.

## Reproduce

Use the pinned [Phase 0 manifest](manifest.yaml) and
[split file](splits/phase0.json) from the worktree root. Set `PHASE0_RUN` to
the existing Phase 0 run directory with its uncompressed, checkpointed
ledger. The results here used `20261114T101651194683Z-f357f34d/run-02`.
The [Phase 0 instructions](README.md) give the input and checkpoint
preparation steps. If the archived run is unavailable, reproduce the
source with the following command after preparing those inputs.

```sh
HF_HUB_OFFLINE=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 \
FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED=1 \
uv run --locked --extra dev --extra mcp --extra timestral python -m benchmarks.run \
  --manifest benchmarks/manifest.yaml --split-file benchmarks/splits/phase0.json \
  --providers baseline timestral --output .local/phase3-source
```

```sh
PHASE0_RUN=.local/phase3-source
uv run --locked --extra dev --extra mcp python -m benchmarks.calibration \
  --source-run "$PHASE0_RUN" --manifest benchmarks/manifest.yaml \
  --split-file benchmarks/splits/phase0.json --output .local/phase3 --export-quantiles

MPLCONFIGDIR=.local/matplotlib \
uv run --locked --extra dev --extra mcp --with matplotlib==3.10.8 \
  python -m benchmarks.calibration_plot --output .local/phase3
```

The output includes coverage and counts by domain/lead and series/lead,
CRPS and pinball by series/lead, a JSON audit with input digests and
eligibility counts, and three PNG reliability diagrams. With
`--export-quantiles`, each series has a gzip JSONL file of issued
validation quantiles. Columns correspond to the explicit probability grid
and rows to the ordered target timestamps. Local outputs contain licensed
benchmark-derived data and stay under ignored `.local/`.

## Calibration and availability

- The replay verifies the frozen calendar and split membership before
  reading forecasts and vintages. The Phase 0 residual panels identify
  matching forecast runs, scored outcomes and snapshots. The SQLite
  archive is read-only. A scored final partition, unreserved final
  origin, or holdout forecast or residual row fails the audit.
- Split CQR takes the signed score
  `max(Q_lower - y, y - Q_upper)` and divides by the issued 90% width
  (with a positive floor). The per-series, per-lead pool uses development
  labels with `available_at <= first_validation_origin`. At miscoverage
  alpha the offset is the `ceil((n + 1) * (1 - alpha))`th score, rescaled
  to the current forecast width. Three development origins are available
  for M4 D3, below the nine required for a finite 90% interval. That
  series borrows normalized same-lead development scores from M4 D1 and
  D2. Its validation origins remain in all comparisons.
- Adaptive conformal starts from the same fixed score pools and nominal
  alpha. For each series, lead and level it updates alpha by
  `0.01 * (nominal_miscoverage - missed)`, using a finite-rank projection.
  The learning rate is fixed before validation. A miss is calculated
  against the **issued, nested** interval after the target's recorded
  availability time, processing available outcomes before issuance at the
  same timestamp. Each outcome updates once. The replay assumes the
  Phase 0 vintage model of availability at bucket end. Release dates and
  subsequent revisions in the original sources were unavailable.
- Calibration adjusts the six central bounds, preserves the median,
  expands outer bounds when necessary to nest intervals, and interpolates
  shifts over the remaining provider quantiles with monotonic repair.
  This is a finite, delayed ACI variant. Dependent, overlapping horizons,
  normalization, pooling and the finite-rank projection make coverage an
  empirical check here.
- CRPS is integrated exactly for the piecewise-linear quantile function
  implied by each method's provider grid, with flat extrapolation past
  the 1st and 99th percentiles. This estimates CRPS for the represented
  distributions. The same interpolation and tails apply to all methods.
  We report CRPS in each series' native units and compute its percentage
  change from the matched original. Negative change is improvement.

Methods follow [Romano, Patterson and Candès](https://arxiv.org/abs/1905.03222)
and [Gibbs and Candès](https://arxiv.org/abs/2106.00170).

## Coverage on frozen validation

Values are percentages in nominal order **50 / 80 / 90**. Counts are
forecast–outcome cells per method and level. Domain coverage micro-averages
eligible cells. The lead-level comparison micro-averages only the series
in that domain that issue that lead. Counts include repeated target dates
from overlapping windows.

| Domain | Cells | Original | CQR | Adaptive |
| --- | ---: | --- | --- | --- |
| Retail | 10,369 | 57.02 / 86.86 / 93.65 | 51.54 / 82.38 / 91.07 | 50.04 / 80.31 / 89.91 |
| Energy | 98,064 | 52.88 / 82.43 / 91.62 | 51.94 / 81.09 / 90.90 | 50.30 / 80.21 / 90.20 |
| Macro | 7,098 | 49.14 / 78.71 / 88.33 | **46.63** / 79.01 / 89.91 | 48.80 / 79.88 / 89.18 |
| Web traffic | 5,061 | 51.73 / 81.66 / 90.89 | 52.10 / 80.30 / 89.45 | 50.44 / 79.69 / 89.73 |

Adaptive passes the ±3 percentage point criterion in all four domains at
all three levels. It also passes in every aggregated domain–lead cell,
with a maximum absolute deviation of 2.07 points. Series-level deviations
remain, including M4 D3, with 23 origins and a maximum deviation of 20
points. Split CQR misses the aggregate criterion at the macro 50% level
and misses at least one individual lead in each domain. The original
misses all three retail levels. The two energy series each contribute
2,043 of the 3,601 frozen validation candidates, after the Phase 0
eligibility filters. The other six series contribute every frozen
validation origin.

## CRPS on the same cells

| Series | Cells | Original CRPS | CQR change | Adaptive change |
| --- | ---: | ---: | ---: | ---: |
| Online Retail II | 905 | 4,582.747 | +0.110% | +0.132% |
| M5 retail | 9,464 | 1,787.011 | −1.002% | −0.676% |
| Active power | 49,032 | 0.36682 | −0.068% | −0.007% |
| Reactive power | 49,032 | 0.02818 | −0.036% | +0.174% |
| M4 D1 | 3,388 | 7.39933 | +0.325% | +1.696% |
| M4 D2 | 3,388 | 42.10948 | −0.224% | +2.655% |
| M4 D3 | 322 | 1.60030 | +0.537% | −0.0004% |
| Wikipedia | 5,061 | 3,779,082.085 | −0.302% | +0.275% |

CQR worsens mean CRPS on three series. Adaptive worsens it on five.
Both therefore miss the uniform CRPS non-degradation check.
The 14,668 frozen final origins have zero scored cells. Two executions
over the same source archive produced byte-identical CSV tables, report,
and all eight compressed validation quantile exports.
