"""Register the local stdio MCP server with supported assistant clients.

Each client is checked before the service starts and registered only after the
service is ready. An existing entry with the same name is reused when it is
identical and is never overwritten when it differs.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from .contracts import DomainError
from .platform_files import WINDOWS

CLIENTS = ("codex", "claude-code", "claude-desktop", "none")
DEFAULT_CLIENT_BINARIES = {"codex": "codex", "claude-code": "claude"}


def _run(command):
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise DomainError("local_command_failed", {"operation": command[1]}) from None


def _check_name(name: str) -> None:
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):
        raise DomainError("invalid_mcp_name", {})


def _is_batch_file(binary: str) -> bool:
    return WINDOWS and Path(binary).suffix.lower() in {".cmd", ".bat"}


def _check_batch_arguments(command: list[str]) -> None:
    """Refuse text that cmd.exe would expand or run instead of passing on."""
    for argument in command[1:]:
        # Arguments with spaces are quoted, which keeps the operators literal.
        unsafe = '"%!' if any(c in argument for c in " \t") else '"%!&|<>^()'
        if any(char in argument for char in unsafe):
            raise DomainError(
                "unsafe_client_path",
                {
                    "recovery": "Choose a workspace path without shell characters, or use --client none and add the printed entry yourself."
                },
            )


def server_args(config_path: Path) -> list[str]:
    return ["mcp", "--config", str(config_path)]


def client_snippet(name: str, executable: Path, config_path: Path) -> dict:
    """The generic stdio entry, in the `mcpServers` shape most clients accept."""
    return {
        "mcpServers": {
            name: {"command": str(executable), "args": server_args(config_path)}
        }
    }


def _conflict(client: str, name: str) -> DomainError:
    return DomainError(
        "mcp_entry_conflict",
        {
            "client": client,
            "name": name,
            "recovery": f"Choose a different --mcp-name or review the existing entry in {client}.",
        },
    )


# Codex -----------------------------------------------------------------------


def _codex_entry(codex: str, name: str, executable: Path, config_path: Path) -> str:
    _check_name(name)
    result = _run([codex, "mcp", "list", "--json"])
    try:
        entries = json.loads(result.stdout) if not result.returncode else None
        if not isinstance(entries, list) or not all(
            isinstance(e, dict) for e in entries
        ):
            raise ValueError
    except (ValueError, RecursionError):
        raise DomainError("codex_mcp_list_failed", {}) from None
    for entry in entries:
        if entry.get("name") != name:
            continue
        transport = entry.get("transport")
        if (
            entry.get("enabled") is True
            and isinstance(transport, dict)
            and transport.get("type") == "stdio"
            and transport.get("command") == str(executable)
            and transport.get("args") == server_args(config_path)
            and not transport.get("env")
            and not transport.get("env_vars")
            and not transport.get("cwd")
        ):
            return "existing"
        raise _conflict("codex", name)
    return "pending"


def register_codex(codex: str, name: str, executable: Path, config_path: Path) -> str:
    if _codex_entry(codex, name, executable, config_path) == "existing":
        return "existing"
    command = [codex, "mcp", "add", name, "--", str(executable)]
    command += server_args(config_path)
    if _is_batch_file(codex):
        _check_batch_arguments(command)
    result = _run(command)
    if result.returncode:
        raise DomainError("codex_mcp_add_failed", {"name": name})
    return "added"


# Claude Code -----------------------------------------------------------------


def _claude_code_state() -> Path:
    base = os.environ.get("CLAUDE_CONFIG_DIR")
    return Path(base) / ".claude.json" if base else Path.home() / ".claude.json"


def _same_stdio(entry: object, executable: Path, config_path: Path) -> bool:
    return (
        isinstance(entry, dict)
        and entry.get("type", "stdio") == "stdio"
        and entry.get("command") == str(executable)
        and entry.get("args") == server_args(config_path)
        and not entry.get("env")
    )


def _claude_code_entry(name: str, executable: Path, config_path: Path) -> str:
    """Read the user-scope entry without writing Claude Code's own state file."""
    _check_name(name)
    state = _claude_code_state()
    try:
        content = state.read_text(encoding="utf-8-sig")
        servers = json.loads(content).get("mcpServers") or {}
    except FileNotFoundError:
        return "pending"
    except (OSError, ValueError, AttributeError):
        raise DomainError("claude_code_config_unreadable", {}) from None
    if name not in servers:
        return "pending"
    if _same_stdio(servers[name], executable, config_path):
        return "existing"
    raise _conflict("claude-code", name)


def register_claude_code(
    claude: str, name: str, executable: Path, config_path: Path
) -> str:
    if _claude_code_entry(name, executable, config_path) == "existing":
        return "existing"
    entry = {
        "type": "stdio",
        "command": str(executable),
        "args": server_args(config_path),
    }
    if _is_batch_file(claude):
        # npm installs claude.cmd, and cmd.exe mangles the quotes inside JSON.
        command = [claude, "mcp", "add", "--scope", "user", name, "--"]
        command += [str(executable), *server_args(config_path)]
        _check_batch_arguments(command)
    else:
        command = [claude, "mcp", "add-json", "--scope", "user", name]
        command.append(json.dumps(entry))
    result = _run(command)
    if result.returncode:
        raise DomainError("claude_code_mcp_add_failed", {"name": name})
    return "added"


# Claude Desktop --------------------------------------------------------------


def claude_desktop_config() -> Path:
    override = os.environ.get("FORECAST_ANYTHING_CLAUDE_DESKTOP_CONFIG")
    if override:
        return Path(override)
    if sys.platform == "win32":
        return _windows_desktop_config()
    return Path.home() / "Library/Application Support/Claude/claude_desktop_config.json"


def _windows_desktop_config() -> Path:
    """The file Claude Desktop reads, which depends on how it was installed."""
    home = Path.home()
    local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData/Local")
    # The packaged (MSIX) app sees a private copy of AppData.
    for package in sorted(local.glob("Packages/Claude_*/LocalCache/Roaming/Claude")):
        return package / "claude_desktop_config.json"
    roaming = Path(os.environ.get("APPDATA") or home / "AppData/Roaming")
    return roaming / "Claude" / "claude_desktop_config.json"


def _read_desktop(path: Path) -> dict:
    try:
        document = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        raise DomainError("claude_desktop_config_unreadable", {}) from None
    if not isinstance(document, dict) or not isinstance(
        document.get("mcpServers", {}), dict
    ):
        raise DomainError("claude_desktop_config_unreadable", {})
    return document


def _claude_desktop_entry(name: str, executable: Path, config_path: Path) -> str:
    _check_name(name)
    servers = _read_desktop(claude_desktop_config()).get("mcpServers", {})
    if name not in servers:
        return "pending"
    if _same_stdio(servers[name], executable, config_path):
        return "existing"
    raise _conflict("claude-desktop", name)


def register_claude_desktop(name: str, executable: Path, config_path: Path) -> str:
    if _claude_desktop_entry(name, executable, config_path) == "existing":
        return "existing"
    path = claude_desktop_config()
    document = _read_desktop(path)
    servers = document.setdefault("mcpServers", {})
    servers[name] = {"command": str(executable), "args": server_args(config_path)}
    path.parent.mkdir(parents=True, exist_ok=True)
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix=".fa-", suffix=".json")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(document, stream, indent=2)
            stream.write("\n")
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except OSError:
        Path(temporary).unlink(missing_ok=True)
        raise DomainError("claude_desktop_config_write_failed", {}) from None
    return "added"


# Dispatch --------------------------------------------------------------------


def check_client(client, binary, name, executable, config_path) -> str:
    """Fail early on a missing CLI or a conflicting entry; write nothing."""
    if client == "codex":
        return _codex_entry(binary, name, executable, config_path)
    if client == "claude-code":
        return _claude_code_entry(name, executable, config_path)
    if client == "claude-desktop":
        return _claude_desktop_entry(name, executable, config_path)
    _check_name(name)
    return "pending"


def default_name(client, binary, executable, config_path, identity: str) -> str:
    """Pick the entry name a client shows, without writing anything.

    The plain name reads well in every client. A workspace already registered
    under its hashed name keeps it, so rerunning setup never adds a second entry,
    and the hashed name is used when another entry already holds the plain one.
    """
    plain, hashed = "forecast-anything", "forecast-anything-" + identity
    try:
        if check_client(client, binary, hashed, executable, config_path) == "existing":
            return hashed
    except DomainError as error:
        if error.code != "mcp_entry_conflict":
            raise
    try:
        check_client(client, binary, plain, executable, config_path)
    except DomainError as error:
        if error.code != "mcp_entry_conflict":
            raise
        return hashed
    return plain


def register_client(client, binary, name, executable, config_path) -> str:
    if client == "codex":
        return register_codex(binary, name, executable, config_path)
    if client == "claude-code":
        return register_claude_code(binary, name, executable, config_path)
    if client == "claude-desktop":
        return register_claude_desktop(name, executable, config_path)
    return "printed"
