# Phase 1: Ensemble

## Scope

Implement the PDF's Phase 1 on the updated Phase 0 checkout. Keep the frozen
Phase 0 calendars and reserve every final origin. Use the existing point and
marginal-quantile fields in `ForecastResult`; do not change the wire contract.
Use only the statistical providers already benchmarked in Phase 0.

## Steps

1. Add focused failing tests for ensemble aggregation, causal calibration,
   provider registration, and selection through the MCP-backed forecast flow.
2. Implement a `ForecastProvider` ensemble with mean, median, inverse-backtest-
   error weights per series and lead, and ridge stacking per series and lead.
3. Register the ensemble and statistical members for configured and challenger
   forecasts without changing the current Timestral default or approval gates.
4. Extend Phase 0 artifacts with point forecasts for scored origins and build a
   reproducible matched-origin ablation from development/validation only.
5. Use the Phase 0 overlap-aware bootstrap and Diebold-Mariano routines; apply
   Holm correction across ensemble-vs-best-single validation comparisons.
6. Run targeted tests, MCP integration, the repeated benchmark, and the Python
   file-length checker. Confirm zero holdout forecasts and scores.

## Leakage controls

For development predictions, fit from earlier development origins only and
require each calibration target window to have ended by the current origin. For
validation predictions, use only development calibration rows, with the same
target-availability cutoff. Compare every model on the intersection of its
eligible origin IDs within each dataset and partition.
