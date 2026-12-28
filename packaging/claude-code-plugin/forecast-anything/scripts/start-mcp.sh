#!/bin/sh
# Start the installed forecast-anything MCP adapter at the default workspace.
#
# .mcp.json runs it through `git`, because Git brings `sh` on every system,
# including Windows, where no shell of that name is otherwise on PATH.
#
# The adapter applies the workspace token and API URL only when it gets
# --config, so this launcher always passes it. The paths match default_workspace()
# in src/forecast_anything/workspace_paths.py, and the command is the one that
# `uv tool install --python 3.12 "forecast-anything[mcp]"` puts in ~/.local/bin.
set -eu

server="$HOME/.local/bin/forecast-anything"
case "$(uname -s)" in
  Darwin)
    config="$HOME/Library/Application Support/Forecast Anything/config.json"
    ;;
  MINGW* | MSYS*)
    config="${LOCALAPPDATA:-$USERPROFILE/AppData/Local}/Forecast Anything/config.json"
    server="$USERPROFILE/.local/bin/forecast-anything.exe"
    ;;
  *)
    config="${XDG_DATA_HOME:-$HOME/.local/share}/forecast-anything/config.json"
    ;;
esac

if [ ! -x "$server" ]; then
  server="$(command -v forecast-anything || true)"
fi
if [ -z "$server" ]; then
  echo 'forecast-anything is not installed. Run /forecast-anything:setup in Claude Code, or: uv tool install --python 3.12 "forecast-anything[mcp]"' >&2
  exit 1
fi
if [ ! -f "$config" ]; then
  echo 'The forecast-anything workspace is not set up. Run /forecast-anything:setup in Claude Code, or: forecast-anything setup --client none --prepare-model' >&2
  exit 1
fi

exec "$server" mcp --config "$config"
