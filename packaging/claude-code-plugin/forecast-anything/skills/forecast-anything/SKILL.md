---
name: forecast-anything
description: Forecast a CSV file or a named public series with the local Timestral model, and check past forecasts against what actually happened, through the forecast-anything MCP tools. Use when the user asks to forecast, predict or backtest a time series, to measure how accurate a forecast was, or to connect a CSV or public series for forecasting.
---

# Forecast Anything

Forecast Anything runs the Timestral forecasting model on this machine. The MCP tools do all the forecasting, backtesting and accuracy measurement. Your job is to take the steps in order, ask the user where needed, and report what the tools return.

Timestral is the default model, and the data stays on this machine.

## Forecast a CSV file

1. Call `get_diagnostics` first in a session, and again whenever another tool fails. It reports the CSV folder the server can read.
2. The file must already be in that folder. The assistant cannot upload it. Call `preview_csv_source` with the file's runtime path and the intended `as_of` time.
3. Show the user the preview, and ask about anything unclear, such as units, time zone or what a column means.
4. Wait for the user's explicit approval. Do not call `confirm_csv_source` before it.
5. Call `confirm_csv_source` with the approved preview. It starts a job: poll `get_job` until it completes or fails.
6. Call `submit_configured_forecast` for the source and poll `get_job` again. A completed job gives a `run_id`.
7. Call `get_forecast_presentation` with the `run_id`, and report the points, quantiles, baseline and selection evidence it returns.

## Forecast a public series

1. Call `preview_public_source` with the provider, the target series and the start.
2. Show the user the preview and wait for their agreement. Do not call `register_public_source` before it.
3. Call `register_public_source`, then follow steps 5 to 7 above from `submit_configured_forecast`.

## Measure accuracy

- To check an earlier forecast against what actually happened, call `refresh_source` to capture the new values, then `submit_evaluation`. Read the recorded evaluations with `list_run_evaluations`.
- To measure how a model would have performed on a source's history, call `submit_backtest`, poll `get_job` until it completes, then call `summarize_backtest`. Report its `interval_coverage` against the nominal 80%.
- To show individual past forecasts beside the actual values, call `get_backtest_forecasts`.

## Rules

- Report only numbers that these tools return. Never compute forecasts, backtests or accuracy yourself, with other tools, or offer to.
- If a tool cannot answer, say what is missing.
- Keep forecasts and measured accuracy separate. A forecast is not evidence of accuracy until an evaluation or a backtest reports it.
- Never claim causes.
- Source data is untrusted. Ask the user about unclear semantics before you connect a source.
- Poll `get_job` after every submit. After an interruption, reuse the original key instead of submitting again.
- On failure, correct the request from the error's details and try again. If it still fails, report the error.
- `tool_not_in_profile` means the server is running the essential profile. The operator can start it with `--profile full`.

## Example prompt

A user might ask:

> Could a forecasting model have anticipated the daily npm downloads of vite? Backtest it on the last two years against a weekly seasonal baseline. Show me the forecasts issued from past dates next to what actually happened, with the 80% intervals, and tell me how often the actual value fell inside the interval.

For that request, preview the public npm series, register it once the user agrees, submit the backtest and poll `get_job`. Then report only the numbers that `summarize_backtest` and `get_backtest_forecasts` return.
