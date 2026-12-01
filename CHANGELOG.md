# Changelog

All notable changes are listed here. The project follows [semantic versioning](https://semver.org/) from its first PyPI release.

## 0.2.1 (2026-12-01)

- The links on the PyPI project page work: the README now uses absolute URLs.
- The README no longer includes the animated code map.
- The website no longer flashes the finished chart before its drawing animation, and the forecast lines no longer jitter while they appear.

No changes to the package code.

## 0.2.0 (2026-11-29)

The first release on PyPI, as `forecast-anything`.

### For people using an assistant

- `setup --client` registers the MCP server with Claude Desktop, Claude Code or Codex; `--client none` prints a snippet for any other stdio client.
- Linux support: `setup` and `service` manage a systemd user unit, matching the macOS LaunchAgent.
- The default **essential** profile exposes 13 tools for the core journey; `--profile full` exposes all 58.
- The assistant sees the approved CSV folders and their files as `~/...` paths, never the account name. It can refer to a file by its name.
- Failures carry their specific code and safe details. Examples: `unresolved_source_mapping` with the missing roles, a failed run's node and error, and `source_forbidden` with how to grant access.
- Daily date-only values are calendar days, so daylight-saving changes no longer break a daily grid.
- Availability delays: `{"column": "date", "delay": "20h"}` declares when each value becomes known.
- Forecast presentations keep the quantiles nearest 0.1, 0.5 and 0.9.

### Forecasting and evidence

- Backtests issue each forecast when its origin's value is first published. A value published once its target has started is excluded with `history_published_after_target_start`.
- `summarize_backtest` reports how many origins were not scored, and why.
- The seasonal-naive baseline needs only its last season observed, so a few earlier gaps no longer fail a forecast.
- Automatic model choice (`pipeline_auto`) across Timestral 28M and 123M, their ensemble and residual-corrected pipelines. It uses a stability rule fixed on development data, plus a reliability indicator.
- Experimental joint paths from Timestral quantiles (`options.joint_paths`), with no calibration claim.
- The [V1 holdout](benchmarks/v1-holdout-results.md): a pre-registered, single-use evaluation on four public domains, passed in all four.

### For contributors

- `docs/reference.md` is generated from the code and checked in CI.
- A shorter CONTRIBUTING, a code of conduct, issue and pull request templates, and `scripts/check.sh`.
- Ten scoped good first issues.

## 0.1.1

First tagged release candidate: local API, worker, SQLite ledger, MCP stdio adapter, console, and the macOS LaunchAgent.
