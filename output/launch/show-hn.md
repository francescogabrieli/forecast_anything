# Show HN draft

Post on a weekday morning, US time. Replace <REPO> with the public URL.

**Title**

Show HN: Forecast Anything – local Timestral forecasts from your AI assistant, via MCP

**URL:** <REPO>

**Text**

Mistral released Timestral, a small time-series foundation model that runs well on a laptop CPU. I wanted to use it the way I use everything else now: by asking my assistant. Forecast Anything is an MCP server that does that. You point Claude (or any MCP client) at a CSV, and it previews the file, asks what it cannot infer, forecasts, and tells you how much to trust the result.

The part I cared about most is that the numbers stay checkable:

- Every observation records when it became available, and a forecast only sees what was known at its cutoff. A sales total "known at 20:00" cannot leak into a forecast issued at noon.
- Every forecast is stored immutably with its inputs, model revision and assumptions, so you can score it later against what actually happened.
- Backtests replay past cutoffs against a seasonal-naive baseline, and report when there is not enough evidence instead of a flattering number.
- The assistant never makes up numbers: the core computes them, and the model's prose is ignored as evidence.

On accuracy, I make one claim. I wrote down a protocol before running it, and evaluated a reserved holdout once, on four public datasets (M5 retail, household electricity, M4 daily, Wikipedia traffic).

- The automatic choice of checkpoint matched the best single Timestral in every domain.
- Timestral 123M beat seasonal naive everywhere (relative MASE 0.57–0.81).
- It also clearly beat ETS, Theta and AutoARIMA on retail and energy. On M4 daily the classical models were within about 2%.
- The 80% intervals covered 79–84% of outcomes.

The full table, including where it did not win, is in the repo.

Details:

- Everything runs locally on CPU: Python, SQLite, no API key.
- One command sets up Claude Desktop, Claude Code or Codex. macOS and Linux run it as a login service; there is no Windows support yet.
- Timestral's weights have their own license from Mistral (a modified MIT, with a revenue threshold). The code is Apache-2.0.
- It is early. CSV and HTTP JSON sources only for now. Parquet, Google Sheets, Cursor and VS Code support are open good first issues if you want to help.

I'd love feedback on the workflow, and on whether the "availability time" idea makes sense outside the domains I tried.
