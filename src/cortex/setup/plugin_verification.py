"""Prove generated launch, transport and workflow compatibility without a write."""

# cspell:ignore errlog

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory, TemporaryFile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import ListRootsResult, Root
from pydantic import BaseModel, FileUrl, computed_field

from cortex.core.workflow_entries import PACKAGE_ENV
from cortex.discovery.published_inventory import published_tool_names
from cortex.setup.plugin_inventory import (
    SCENARIOS,
    PluginHost,
    PluginInventory,
    PluginMismatch,
    verify_scenarios,
)
from cortex.setup.plugin_launch import GeneratedServer, checked_launch
from cortex.setup.uv_launch import launch_directories
from cortex.tools.session.phase_contracts import RESULT_MODELS
from cortex.tools.session.runtime_capabilities import (
    Digest,
    Revision,
    RuntimeEvidence,
    contract_digest,
)
from cortex.workflow_client import WorkflowRequirements, require_runtime

_HANDOFF = frozenset(
    {
        "init",
        "read",
        "write",
        "write_task",
        "contract",
        "clear",
        "verify_result",
        "replay_result",
        "resume",
        "mark_running",
        "load_dependencies",
        "preview",
        "snapshot",
        "rollback",
    }
)


class PluginVerdict(BaseModel):
    """A failed or incomplete check cannot authorize promotion."""

    host: PluginHost
    revision: Revision
    synapse_revision: Revision
    inventory: Digest
    expected_build: Digest
    observed_build: Digest | None = None
    package: bool = False
    launch: bool = False
    healthy: bool = False
    compatible: bool = False
    issue: str | None = None

    @computed_field
    @property
    def verified(self) -> bool:
        return (
            self.package
            and self.launch
            and self.healthy
            and self.compatible
            and self.expected_build == self.observed_build
            and self.issue is None
        )


def _requirements(build: str) -> WorkflowRequirements:
    verify_scenarios()
    phases: dict[str, str] = {}
    operations: set[str] = set()
    for name, check in SCENARIOS.items():
        operations.update(check.plan)
        pipeline = check.pipeline
        if pipeline:
            contracts = RESULT_MODELS.get(pipeline)
            if not contracts:
                raise ValueError(f"Missing client phase contracts for {name}")
            for phase in contracts:
                phases[f"{pipeline}/{phase}"] = contract_digest(pipeline, phase)
    return WorkflowRequirements(
        build=build, handoff=_HANDOFF, plan=frozenset(operations), phases=phases
    )


def check_plugin_runtime(build: str, runtime: RuntimeEvidence) -> None:
    _requirements(build).check(runtime)
    for name in published_tool_names():
        if name not in (runtime.surface.tools or []):
            raise RuntimeError(f"Missing tool {name}. Rebuild the plugin.")


async def verify_server(session: ClientSession, result: PluginVerdict) -> None:
    """Only inspect the existing health resource on the initialized session."""
    try:
        runtime = await require_runtime(session, WorkflowRequirements())
        result.healthy = True
        result.observed_build = runtime.build
        check_plugin_runtime(result.expected_build, runtime)
        result.compatible = True
    except RuntimeError as error:
        # AI: require_runtime masks raw server errors and names only local requirements.
        result.issue = str(error)[:240]
        result.healthy = result.healthy or result.issue.startswith(
            ("Unknown runtime capabilities.", "Unknown tool inventory.")
        )


def _environment(base: Path) -> dict[str, str]:
    forwarded = (
        "PATH",
        "LANG",
        "LC_ALL",
        "HTTPS_PROXY",
        "NO_PROXY",
        "SSL_CERT_FILE",
        "SSL_CERT_DIR",
        "UV_NATIVE_TLS",
    )
    # AI: The disposable probe overrides even explicitly configured installation caches.
    return {
        **{key: os.environ[key] for key in forwarded if key in os.environ},
        "HOME": str(base),
        "CODEX_HOME": str(base / "codex"),
        "CLAUDE_CONFIG_DIR": str(base / "claude"),
        "XDG_CONFIG_HOME": str(base / "config"),
        "XDG_DATA_HOME": str(base / "data"),
        "XDG_CACHE_HOME": str(base / "cache"),
        "UV_CACHE_DIR": str(base / "uv-cache"),
        "UV_TOOL_DIR": str(base / "uv-tools"),
        "UV_NO_CONFIG": "1",
        "UV_PYTHON": str(Path(sys.executable).resolve()),
        "UV_PYTHON_DOWNLOADS": "never",
        "UV_KEYRING_PROVIDER": "disabled",
        "PYTHONPATH": "",
        "CORTEX_SKIP_SYNAPSE_UPDATE": "1",
        "CORTEX_USE_FALLBACK_ROOT": "0",
        "CORTEX_NATIVE_WORKFLOWS": "1",
    }


async def _probe(server: GeneratedServer, result: PluginVerdict) -> None:
    with (
        TemporaryDirectory(prefix="cortex-plugin-") as temporary,
        TemporaryFile(mode="w+") as errors,
    ):
        home = Path(temporary).resolve()
        workspace = home / "workspace"
        workspace.mkdir()
        parameters = StdioServerParameters(
            command=server.command,
            args=server.args,
            cwd=workspace,
            # BELIEF: checked_launch has verified and expanded the package
            # reference. Keep the installation's uv paths out of the probe.
            env={**_environment(home), PACKAGE_ENV: server.env[PACKAGE_ENV]},
        )

        async def roots(context: object) -> ListRootsResult:
            return ListRootsResult(
                roots=[Root(uri=FileUrl(workspace.as_uri()), name="probe")]
            )

        async with (
            asyncio.timeout(90),
            stdio_client(parameters, errlog=errors) as (reader, writer),
            ClientSession(reader, writer, list_roots_callback=roots) as session,
        ):
            _ = await session.initialize()
            await verify_server(session, result)


def initial_verdict(inventory: PluginInventory, host: PluginHost) -> PluginVerdict:
    return PluginVerdict(
        host=host,
        revision=inventory.revision,
        synapse_revision=inventory.synapse_revision,
        inventory=inventory.fingerprint(),
        expected_build=inventory.build,
    )


async def verify_host(
    inventory: PluginInventory,
    host: PluginHost,
    marketplace: Path,
    installed: Path | None = None,
) -> PluginVerdict:
    """Inspect one generated marketplace or its separately installed plugin."""
    original = marketplace / "plugins/cortex"
    result = initial_verdict(inventory, host)
    try:
        inventory.check_catalog(host, marketplace)
        inventory.check_bundle(host, original, installed)
        result.package = True
        server = checked_launch(inventory, host, original, installed)
        result.launch = True
        await _probe(server, result)
        if checked_launch(inventory, host, original, installed) != server:
            result.issue = "Launch changed during verification."
        inventory.check_catalog(host, marketplace)
    except PluginMismatch as error:
        result.issue = str(error)[:240]
    except Exception:
        # AI: Transport errors and validation details can expose user paths and secrets.
        result.issue = (
            "Cannot read or initialize Cortex plugin. Check the package and uv."
        )
    return result


async def verify_distribution(
    inventory: PluginInventory,
    output: Path,
    host: PluginHost | None = None,
    installed: Path | None = None,
) -> list[PluginVerdict]:
    """Run sequentially so both launchers use distinct disposable state."""
    if installed is not None and host is None:
        raise ValueError("An installed plugin needs its host")
    hosts = (host,) if host else tuple(PluginHost)
    return [
        await verify_host(inventory, name, output / name, installed) for name in hosts
    ]


def _options() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--source", type=Path, default=Path.cwd())
    _ = parser.add_argument("--wheel", type=Path, required=True)
    _ = parser.add_argument("--output", type=Path, required=True)
    _ = parser.add_argument("--host", type=PluginHost, choices=list(PluginHost))
    _ = parser.add_argument("--installed", type=Path)
    _ = parser.add_argument("--uv-cache-dir", type=Path)
    _ = parser.add_argument("--uv-tool-dir", type=Path)
    args = parser.parse_args()
    if args.installed and not args.host:
        parser.error("--installed requires --host")
    for candidate in (args.output, args.installed):
        if candidate and args.wheel.resolve().is_relative_to(candidate.resolve()):
            parser.error("Use the independent assembly wheel")
    return args


def main() -> int:
    args = _options()
    try:
        dirs = launch_directories(args.uv_cache_dir, args.uv_tool_dir)
        expected = PluginInventory.capture(args.source.resolve(), args.wheel, dirs)
        results = asyncio.run(
            verify_distribution(expected, args.output, args.host, args.installed)
        )
    except Exception:
        # AI: Low-level Git and archive errors can contain host paths or credentials.
        print(
            json.dumps(
                {
                    "verified": False,
                    "issue": "Check source, Synapse pin and independent wheel.",
                }
            )
        )
        return 1
    print(json.dumps([r.model_dump(mode="json") for r in results], sort_keys=True))
    return 0 if all(result.verified for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
