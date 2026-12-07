# Releasing to PyPI

`.github/workflows/publish.yml` publishes `forecast-anything` when a tag `vX.Y.Z` that matches `version` in `pyproject.toml` is pushed. It builds the wheel and source distribution, runs `scripts/check_release.py --artifact-only`, then uploads with PyPI trusted publishing. The same build job also builds the Claude Desktop extension, `forecast-anything-<version>.mcpb`, with `scripts/build_mcpb.py` and validates its manifest with the pinned `@anthropic-ai/mcpb` CLI. The extension is uploaded as a separate artifact, so the PyPI upload holds only the wheel and source distribution. After PyPI succeeds, the workflow creates a GitHub Release for the same tag, attaches the wheel, the source distribution and the extension, and generates release notes. No PyPI token is stored in the repository.

## One-time setup (owner)

1. Create or sign in to the PyPI account that will own the project.
2. On PyPI, open *Your account → Publishing → Add a new pending publisher* and enter:
   - PyPI project name: `forecast-anything`
   - Owner and repository: the GitHub repository that will publish (after the public move, the new public repository)
   - Workflow name: `publish.yml`
   - Environment name: `pypi`
3. In the GitHub repository, create an environment named `pypi` (*Settings → Environments*). Add required reviewers if every upload should need a manual approval.

## Each release

1. Update `version` in `pyproject.toml` and in `packaging/claude-code-plugin/forecast-anything/.claude-plugin/plugin.json`, then merge the change to `main`. The two versions must be equal: `tests/unit/test_claude_code_plugin.py` fails otherwise. Claude Code keeps an installed plugin at its `version` until that value changes, so a release that changes the plugin needs the bump.
2. Tag the merge commit and push the tag:

   ```sh
   git tag v0.3.6
   git push origin v0.3.6
   ```

3. Approve the `pypi` environment deployment if reviewers are required.
4. Check the PyPI project page and the automatically created GitHub Release. The release job runs only after the PyPI upload succeeds.

A tag that does not match `pyproject.toml` stops the workflow before anything is built or uploaded.

## After the first release

Users can then install and set up with one command, for example:

```sh
uvx --from "forecast-anything[mcp]" forecast-anything setup --client claude-code --prepare-model
```

Model code and weights stay outside the package: `--prepare-model` (or `forecast-anything model prepare`) downloads the pinned Timestral revision after the user has reviewed its separate weights license.
