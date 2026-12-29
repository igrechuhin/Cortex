"""Typed reads of the existing generated MCP and startup command contracts."""

import shlex
from enum import Enum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from cortex.core.workflow_entries import PACKAGE_ENV
from cortex.setup.plugin_inventory import (
    PluginHost,
    PluginInventory,
    PluginMismatch,
    file_digest,
)


class GeneratedServer(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command: str
    args: list[str]
    env: dict[str, str]


class StartupKind(str, Enum):
    COMMAND = "command"


class StartupCommand(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: StartupKind = Field(alias="type")
    command: str
    timeout: int


class StartupGroup(BaseModel):
    hooks: list[StartupCommand]


class HookEvents(BaseModel):
    session_start: list[StartupGroup] = Field(alias="SessionStart")


class HookConfiguration(BaseModel):
    hooks: HookEvents


class McpConfiguration(BaseModel):
    servers: dict[str, GeneratedServer] = Field(alias="mcpServers")


def read_plugin_launch(root: Path) -> tuple[GeneratedServer, StartupCommand]:
    server = McpConfiguration.model_validate_json(
        (root / ".mcp.json").read_text()
    ).servers["cortex"]
    hooks = HookConfiguration.model_validate_json(
        (root / "hooks/hooks.json").read_text()
    )
    return server, hooks.hooks.session_start[0].hooks[0]


def _wheel_path(host: PluginHost, root: Path, requirement: str) -> Path:
    # AI: Decode file URIs exactly once. Reject remote hosts and aliases before I/O.
    if requirement.startswith("file:///"):
        target = Path.from_uri(requirement)
        if target.as_uri() == requirement and ".." not in target.parts:
            return target
    prefix = "${CLAUDE_PLUGIN_ROOT}/dist/"
    if host is PluginHost.CLAUDE and requirement.startswith(prefix):
        name = requirement.removeprefix(prefix)
        if name == Path(name).name and name.endswith(".whl"):
            return root.resolve() / "dist" / name
    raise ValueError("Unsupported plugin wheel reference")


def _checked_reference(
    host: PluginHost, root: Path, requirement: str, inventory: PluginInventory
) -> str:
    target = _wheel_path(host, root, requirement)
    if (
        target.name != inventory.wheel_name
        or file_digest(target) != inventory.wheel_digest
    ):
        raise PluginMismatch(f"{host} launch wheel differs from trusted build")
    # AI: Never decode an escaped path into a requirement with marker syntax.
    return requirement if requirement.startswith("file:") else str(target)


def checked_launch(
    inventory: PluginInventory,
    host: PluginHost,
    original: Path,
    installed: Path | None = None,
) -> GeneratedServer:
    """Resolve both generated references without running the startup shell."""
    root = installed or original
    inventory.check_bundle(host, original, installed)
    server, startup = read_plugin_launch(root)
    arguments = shlex.split(startup.command)
    mcp = _checked_reference(host, root, server.args[3], inventory)
    hook = _checked_reference(
        host, root, arguments[arguments.index("--from") + 1], inventory
    )
    if mcp != hook:
        raise ValueError(f"{host} startup and MCP launch different wheels")
    if server.command != "uv" or server.args != [
        "tool",
        "run",
        "--from",
        server.args[3],
        "python",
        "-m",
        "cortex.setup.plugin_server",
    ]:
        raise ValueError(f"Unexpected {host} MCP command")
    # AI: A Claude cache can contain the actual skill even when its wheel
    # uses an absolute URI. Codex always uses the original marketplace URI.
    if host is PluginHost.CLAUDE:
        server.env[PACKAGE_ENV] = str(root.resolve())
    server.args[3] = mcp
    return server
