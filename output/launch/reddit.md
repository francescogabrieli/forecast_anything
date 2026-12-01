# Reddit drafts

Read each community's rules first. r/datascience and r/Python limit self-promotion: post only where it is allowed (for example a weekly thread), answer comments, and disclose that you are the author. Replace <REPO>.

## r/LocalLLaMA

**Title:** Running Mistral's Timestral (28M/123M) locally on CPU, driven from Claude over MCP: a holdout eval and an open-source server

I built an MCP server that runs Timestral locally and lets an assistant forecast your CSVs. A few things that might interest this sub:

- **Hardware.** CPU only, fp32. 123M takes well under a second per daily forecast batch, and 28M is faster. No API key, and nothing leaves the machine.
- **Pinned and verified.** Weights and inference code are pinned to exact revisions, with fp32 parity checked against the official API.
- **28M vs 123M.** On a pre-registered holdout, 123M was better on retail, energy and web traffic; 28M was 0.1% better on M4 daily. Against seasonal naive, 123M had a relative MASE of 0.57–0.81.
- **License.** The weights license is Mistral's modified MIT with a revenue threshold; the code is Apache-2.0.

Repo and full results: <REPO>

## r/datascience

**Title:** A forecasting tool that enforces "what was known when": availability times, immutable runs, and a single pre-registered holdout

Most forecasting mistakes I have made were leakage: using a value before it was actually published. This open-source tool makes the availability time explicit for every observation, and refuses anything not available at the forecast cutoff. It runs Timestral locally and is driven from an AI assistant over MCP.

For evaluation, I pre-registered a protocol and evaluated a reserved holdout once, on M5, household electricity, M4 daily and Wikipedia traffic. Results, including where ETS, Theta and AutoARIMA came within about 2%, are published in full, with paired block bootstrap intervals and Holm-adjusted Diebold–Mariano tests.

Happy to discuss the protocol or the backtest design. <REPO>

## r/Python

**Title:** Forecast Anything: a typed, local forecasting service (FastAPI, Pydantic, SQLite) with an MCP adapter

Built with Python 3.12+, uv, FastAPI, Pydantic v2 and SQLite. It is tested on 3.12 and 3.14, with over 1,300 tests and no model weights needed for routine tests.

The architecture might be interesting on its own:

- a deterministic core that validates typed forecast graphs;
- an immutable ledger with ordered migrations;
- a durable job queue with leases;
- an MCP adapter that computes nothing and calls the loopback API.

Contributions are welcome: there are scoped good first issues, such as a semicolon-CSV option, a Parquet connector and Cursor registration. <REPO>

## r/ClaudeAI

**Title:** I made an MCP server so Claude can forecast your spreadsheets locally, and tell you how much to trust it

Setup is one command: `forecast-anything setup --client claude-desktop --prepare-model`. Then drop a CSV in the folder it gives you and ask Claude something like "forecast the next two weeks and tell me how much to trust it".

Claude previews the file, asks only what it cannot infer (for example when each day's number is known), runs the forecast locally with Mistral's Timestral, and compares it with a simple baseline on your own history. The numbers come from the tool, not from Claude. It runs on macOS and Linux, and is free and open source. <REPO>
