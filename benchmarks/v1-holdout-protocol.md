# V1 holdout protocol

This protocol is fixed before the final holdout is evaluated. It is evaluated **once**. `benchmarks/v1_holdout.py` refuses to run unless this file's SHA-256 matches the value recorded in that module, so any later change to the protocol is visible in git history.

## Question

Does the product's automatic model choice (`pipeline_auto`), frozen on development data only, lose accuracy against the best single Timestral checkpoint on data that no decision has seen?

This is the only quantitative claim the project makes about the model. Every other number in the report is descriptive.

## Data

- Manifest `benchmarks/phase1c-manifest.yaml` and frozen split `benchmarks/splits/phase1c.json`. The runner validates both with the same checks as the development runs before loading any model.
- Only the `final` partition of the four primary datasets:

  | Dataset | Domain | Horizon | Final origins (series × origins) |
  | --- | --- | ---: | ---: |
  | `m5_hierarchy` | retail | 28 | 924 |
  | `energy_reactive` | energy | 24 | 77 |
  | `m4_daily` | macro | 14 | 400 |
  | `wikipedia` | web_traffic | 7 | 11 |

- `energy_active` has no eligible final targets. The GIFT datasets are exploratory and are not evaluated.
- Final targets were checked against the archive of every previously scored timestamp when the split was frozen. No final forecast, score or residual has ever been computed, and development data were prepared only through the last selection target.
- The runner prepares the four primary datasets through their final targets from the raw sources, into its own output directory, after every precondition has passed. The frozen split then confirms the calendars are unchanged.

## Models and requests

- The same six providers and request construction as the development runner (`benchmarks/phase1b_runner.py`): `seasonal_naive`, `ets`, `theta`, `autoarima`, `timestral_28m`, `timestral_123m`, at their pinned revisions.
- On retail, Timestral receives the same known-future calendar features as in development (SNAP days and completed-week prices). The features are loaded only through the final target end.
- CPU, fp32, 4 Torch threads, `HF_HUB_OFFLINE=1`.

## Frozen decision

The automatic choice was fixed in Phase 6 on exploration origins only. Selector revision `pipeline-auto-dev-selection-v4`, rule `significance_consistent_blocks_then_crps`, projection `5e6a29c2…`. It selected `timestral_123m` in all four domains:

| Domain | Automatic choice |
| --- | --- |
| retail | `timestral_123m` |
| energy | `timestral_123m` |
| macro | `timestral_123m` |
| web_traffic | `timestral_123m` |

The holdout forecast of the automatic choice is therefore the `timestral_123m` forecast. No selection is recomputed on the holdout.

## Metrics

Metrics are computed by the development scoring code (`score_window`, then `summarize`): each series is averaged first, then the series within a domain.

- **MASE:** mean absolute error divided by the in-sample seasonal-naive scale of that origin's history.
- **CRPS:** computed from the forecast quantiles.
- **Coverage:** empirical coverage of the 50%, 80% and 90% central intervals. Descriptive only.

## Primary criterion

For each domain, let the reference be the single Timestral checkpoint (`timestral_28m` or `timestral_123m`) with the lower **holdout** MASE; a tie goes to `timestral_28m`. Choosing the reference on the holdout makes the comparison stricter than the development one. It measures the cost of having chosen without seeing the holdout.

- MASE ratio = MASE(automatic) / MASE(reference) ≤ **1.01**
- CRPS ratio = CRPS(automatic) / CRPS(reference) ≤ **1.05**

**V1 passes only if both ratios hold in all four domains.** Otherwise the report states which domain and ratio failed, and the project makes no V1 accuracy claim.

## Secondary, descriptive results

These are reported whatever the outcome, and are not used for any decision:

- MASE, CRPS and interval coverage for every provider in every domain.
- `timestral_123m` against `seasonal_naive`, `ets`, `theta` and `autoarima`:
  - the relative MASE;
  - a paired bootstrap 95% interval, with the same block bootstrap and seeds derived as in development;
  - a Diebold–Mariano test, with Holm adjustment within each domain.

## Execution rules

1. **Approval.** The run needs `FORECAST_ANYTHING_V1_HOLDOUT_APPROVED=1`, the two Timestral weight approvals and the `--consume-final-holdout` flag.
2. **One evaluation.** If the output directory already holds a report, the runner refuses to run.
   - After a crash, it resumes from its checkpoint only when the recorded identity is identical: protocol hash, split, data, source files and provider revisions.
   - A resumed run is the same single evaluation, not a second look.
3. **No changes before the run.** Between the commit of this protocol and the run, the providers, the scoring code and the data stay unchanged. The identity records their hashes.
4. **Publication.** The report is published as `benchmarks/v1-holdout-results.md`, whatever the result.
5. **No tuning afterwards.** After the run, no model, option or rule is tuned against these origins. Any later evaluation needs a new, previously unseen holdout.
