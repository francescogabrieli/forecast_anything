# Phase 2 — Residual correction on M5

Phase 2 adds one global ridge per ablation, pooled across all origins and
all 28 leads of the M5 aggregate. The label is observed units minus the
issued Timestral 28M point forecast. The estimate is added to the same point
forecast and preserves its units and target grid. The corrected result is
point-only, so the Phase 0 scorer marks its weighted quantile loss as
unavailable. The uncorrected Timestral retains its original quantiles.

## Reproduce the comparison

Use the pinned [Phase 0 manifest](manifest.yaml) and
[split](splits/phase0.json) from the repository root. Place the authorized M5
bundle and checksum register in `.local/data/m5/`, and use the other pinned
Phase 0 inputs or the existing verified prepared data in `.local/data/`.
The M5 files remain local. The [Phase 0 instructions](README.md) cover data
and checkpoint preparation.

```sh
HF_HUB_OFFLINE=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
FORECAST_ANYTHING_TIMESTRAL_WEIGHTS_APPROVED=1 \
uv run --locked --extra dev --extra mcp --extra timestral python -m benchmarks.run \
  --manifest benchmarks/manifest.yaml --split-file benchmarks/splits/phase0.json \
  --datasets m5_retail --providers baseline timestral --output .local/phase2-source

OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1 \
uv run --locked --extra dev --extra mcp python -m benchmarks.residual_ablation \
  --manifest benchmarks/manifest.yaml --split-file benchmarks/splits/phase0.json \
  --source-run .local/phase2-source --output .local/phase2
```

The first command checks the complete frozen calendar before issuing forecasts
for M5. The second writes `.local/phase2/ablation.csv` and
`.local/phase2/report.json` with paired comparisons, tuning losses,
Diebold–Mariano results, input hashes and the holdout audit. It accepts a
compatible Phase 0 replay that includes the two providers' forecasts and the
Timestral residual panel. The M5 split had 675 development candidates, of
which 620 had the required 56 observations of context, and 338 matched
validation origins. The 818 final origins have zero forecasts, score rows,
residuals or metrics.

## Alignment and availability

Phase 0 sums unit sales for all 30,490 item-store pairs in CA, TX and WI.
M5 trading day `d` maps to the observation at 00:00 UTC on `d+1`. Every
target-date lookup uses that right endpoint. Features use the inclusive
`available_at <= origin` rule from Timestral's `known_future` branch.

| Feature group | Inputs and availability |
| --- | --- |
| History | Normalized forecast lead, means of the last 7 and 28 historical sales values from the Phase 0 issuance history, and lead-28 Timestral residuals at origin, origin minus 6 days and origin minus 13 days. The lag numbering counts the latest completed day as day 1. Residual means, population standard deviations and coverage use the latest 7 and 28 completed days. Missing lags and empty summaries are zero with coverage reported to the model. A residual enters only after its Phase 0 panel's archived availability timestamp. |
| Calendar | Day-of-week indicators, annual sine and cosine, 15 recurring US holidays and observances, and days immediately before and after Thanksgiving and Christmas. Recurring dates are treated as known at issuance. The M5 target covers US stores, so Italian and European jurisdiction-specific holidays are outside this replay. Event schedules with undocumented announcement times, including sports fixtures, are excluded. |
| External promotion | The three state SNAP schedule flags for the target trading day. The benchmark treats the recurring schedules as known in advance. Each flag enters once for its state and receives a learned coefficient at the national aggregate. The features use no sales-derived state weights. |
| External price | For the latest fully closed Walmart week at the origin, join `sell_prices.csv` by exact item-store pair and `wm_yr_wk`. Use equal-weight mean USD price of listed pairs, share of the full universe with a price, and share of comparable pairs with a price decrease since the immediately preceding week. The price decrease is a proxy. The M5 bundle includes no item-level promotion schedule or historical publication timestamps for prices. Missing weeks have an explicit availability indicator. |

The historical release assumptions are end-of-bucket for sales, end-of-week
for prices, and advance knowledge for the recurring calendar and SNAP
schedule. The competition bundle contains retrospective files, so the
evaluation checks point-in-time eligibility under these assumptions.
No target-week price, quantity-weighted price index, or historical SNAP
redemption count enters the model. See the
[M5 Competitors' Guide](https://storage.googleapis.com/kaggle-forum-message-attachments/772349/15032/M5-Competitors-Guide-Final-10-March-2020.pdf).

For each ablation, three 56-origin rolling assessments at the end of
development select alpha by mean origin MAE from
`0.001, 0.01, 0.1, 1, 10`. Each fold fits and standardizes only earlier
development windows with all target labels available at the first
assessment origin. Before the first validation origin, fit once using all
eligible development windows, then freeze the coefficients and scaling.
Validation can use earlier validation residuals as inputs after they
mature. Validation observations never fit a coefficient, set a scale, or
select alpha. The full pipeline is the prespecified candidate for the
acceptance criterion.

Numeric results stay in the local run artifacts under ignored `.local/`.
