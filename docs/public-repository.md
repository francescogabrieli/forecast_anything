# Launch checklist

This page tracks what must be true before the repository becomes public. The items marked **owner** need a decision or an account only the owner has.

## Done

- No credentials in history. The full reachable history (every branch and tag) was scanned for API keys, tokens and private keys, with no match.
- Internal working plans removed from the tree. All public documentation is in English.
- README, CONTRIBUTING, code of conduct, security policy, issue and PR templates, and a generated reference that CI keeps current.
- Ten good first issues with fixtures and acceptance criteria.
- A pre-registered, single-use [holdout evaluation](../benchmarks/v1-holdout-results.md), with results published.
- `scripts/export_public_history.sh`, which creates a single-commit branch for the first push of a new repository.

## Owner decisions

1. **Owner and name.** Choose a personal account or an organization, and the repository name. The README and issue templates link to `francescogabrieli/forecast_anything`; update them if the name changes.
2. **Clean history.** The current history records a personal email address as commit author. To start the public repository from one commit with your GitHub noreply address:

   ```sh
   scripts/export_public_history.sh "Your Name" "ID+login@users.noreply.github.com"
   git push <new-public-remote> public-main:main
   ```

   The script refuses to run with uncommitted tracked changes, and pushes nothing itself.
3. **Repository settings, on the new repository:**
   - enable private vulnerability reporting;
   - protect `main` (required checks: Python 3.12, Python 3.14, Forecast console);
   - enable Issues and, optionally, Discussions;
   - recreate the labels (`good first issue`, `area: connector`, `area: operator`, `area: mcp-client`) and move the open issues.
4. **About box.** Description: *Forecast anything, and check it later: local time-series forecasts over MCP, with stored evidence.* Topics: `mcp`, `forecasting`, `time-series`, `timestral`, `claude`, `model-context-protocol`, `python`.
5. **Contact.** An address or channel for code of conduct reports, to add to `CODE_OF_CONDUCT.md`.
6. **PyPI.** Last, after the repository is public. See [releasing](releasing.md).

## Before each release

- Verify installation from a clean environment on macOS and Linux, from the built wheel.
- Complete the [quickstart](quickstart.md) from that artifact, and check that the README matches the [capability matrix](capabilities.md).
- Verify the website and the package publication separately.
