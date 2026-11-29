# Roadmap

Forecast Anything makes Timestral usable from any assistant over MCP: connect a CSV, ask for a forecast, and check later whether it was right. The primary interface is MCP; the optional console shows forecasts, inputs and evidence in detail.

## Done for the first release

- **Assistant setup.** One command registers the server with Claude Desktop, Claude Code or Codex, and runs the workspace as a login service on macOS and Linux.
- **A guided first forecast.** CSV preview and confirmation with explicit availability time, unit, cadence and timezone. Calendar-day handling across daylight-saving changes. Availability delays such as "known at 20:00".
- **Evidence.** Immutable records, backtests that respect publication delays, later scoring against observed values, and errors that name what failed and how to fix it.
- **One measured claim.** A [pre-registered, single-use holdout](../benchmarks/v1-holdout-results.md) on four public domains.
- **For contributors.** A generated reference, a short contributing guide, a single check script and scoped good first issues.

## Next

1. **Distribution.** Publish to PyPI so installation is `uv tool install "forecast-anything[mcp]"`.
2. **More sources.** Semicolon-separated exports, Parquet and Google Sheets, followed by other connectors. Most of these are open [good first issues](https://github.com/francescogabrieli/forecast_anything/labels/good%20first%20issue).
3. **More assistants.** Registration for Cursor and VS Code.
4. **Publication lags of a whole period or more.** Backtests forecast from the last available value over a longer horizon, and score only the target cells.
5. **Uncertainty you can rely on.** Measure interval coverage in product backtests, not only on the V1 holdout, and calibrate joint paths before making probability claims.
6. **Windows support.** Process supervision that does not depend on POSIX.

The optional console and scenarios are maintained, but they are not the focus. Autonomous discovery is deferred. Support for a new model or source must come with documented input requirements and comparable evaluation evidence.

## Documentation

- [Quickstart](quickstart.md) and [installation](installation.md)
- [MCP tools and workflows](implementation/mcp.md) and the [generated reference](reference.md)
- [Capabilities and tested environments](capabilities.md)
- [Quality roadmap](quality-roadmap.md)
- [Assistant interface decision](decisions/assistant-interface.md) and [discovery runtime decision](decisions/agent-runtime.md)
- [Benchmarks](../benchmarks/README.md) and the [V1 holdout protocol](../benchmarks/v1-holdout-protocol.md)
