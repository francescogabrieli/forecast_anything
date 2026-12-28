"""The setup, service and doctor commands, which act on the installed program."""

import json
import os
import sqlite3
import sys
from pathlib import Path

from .contracts import DomainError
from .diagnostics import diagnose_workspace
from .platform_files import WINDOWS
from .setup_local import default_workspace, setup, user_service
from .workspace_config import load_workspace


def _installed_executable() -> Path:
    """The installed command that a login service and MCP clients can start."""
    executable = Path(sys.argv[0]).resolve()
    if not WINDOWS:
        valid = executable.name == "forecast-anything" and os.access(
            executable, os.X_OK
        )
    else:
        # The console script reports itself without its .exe suffix.
        if not executable.suffix:
            executable = executable.with_name(executable.name + ".exe")
        valid = (
            executable.name.lower() == "forecast-anything.exe" and executable.is_file()
        )
    if not valid:
        raise DomainError(
            "installed_entrypoint_required",
            {
                "recovery": "Run the installed forecast-anything executable from its environment's scripts directory."
            },
        )
    return executable


def run(args) -> int:
    try:
        if args.command == "setup":
            result = setup(
                args.workspace or default_workspace(),
                args.csv_root,
                args.port,
                args.client_bin,
                args.mcp_name,
                args.prepare_model,
                _installed_executable(),
                timestral_model=args.timestral_model,
                model=args.model,
                client=args.client,
            )
        elif args.command == "service":
            service = user_service(args.config, _installed_executable())
            result = service.run(args.action)
        else:
            result = diagnose_workspace(load_workspace(args.config))
    except DomainError as error:
        print(error.model_dump_json(), file=sys.stderr)
        return 2
    except (OSError, ValueError, sqlite3.Error):
        print(
            json.dumps(
                {
                    "code": "local_configuration_error",
                    "details": {
                        "recovery": "Check that the workspace config is valid and the workspace and service directories are accessible."
                    },
                }
            ),
            file=sys.stderr,
        )
        return 2
    print(json.dumps(result))
    if args.command == "setup":
        registered = result["mcp"]["registration"] in {"added", "existing", "printed"}
        return 0 if result["ready"] and registered else 1
    if args.command == "doctor" or args.action == "status":
        return 0 if result["ready"] else 1
    return 0
