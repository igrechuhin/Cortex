"""Prove managed host commands against live stdio without changing any install."""

# cspell:ignore urlsafe writestr

import base64
import hashlib
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryFile
from zipfile import ZipFile

import pytest
from mcp import ClientSession
from mcp.client.stdio import stdio_client

from cortex.experience.workflow_identity import digest
from cortex.setup.plugin_inventory import PluginHost, file_digest
from cortex.setup.plugin_launch import read_plugin_launch
from cortex.setup.updates.binding import bind_installation
from cortex.setup.updates.state import Installation, Release
from cortex.tools.session.runtime_build import LOADED_BUILD
from cortex.workflow_client import WorkflowRequirements, require_runtime
from tests.helpers.real_plugin_fixture import RealPlugin, build_real_plugin
from tests.helpers.uv_test_state import UvTestState, owned_uv_state
from tests.tools.test_plugin_updates import Script


@asynccontextmanager
async def managed_session(
    home: Path, host: PluginHost, uv: UvTestState
) -> AsyncIterator[ClientSession]:
    root = home / "marketplaces" / host / "plugins/cortex"
    server, startup = read_plugin_launch(root)
    plugin = RealPlugin(root=root, host=host, server=server, startup=startup)
    workspace = uv.base / "consumer"
    workspace.mkdir(exist_ok=True)
    async with (
        stdio_client(plugin.parameters(workspace, uv)) as (reader, writer),
        ClientSession(reader, writer) as client,
    ):
        _ = await client.initialize()
        yield client


def prepare_managed(uv: UvTestState) -> Path:
    home = uv.base / "managed"
    source = uv.base / "scripted"
    (source / ".git").mkdir(parents=True)
    with TemporaryFile(mode="w+") as errors:
        plugin = build_real_plugin(uv, PluginHost.CODEX, errors)
    (wheel,) = (uv.base / "built-wheel").glob("*.whl")
    record = bind_installation(
        home, source, plugin.root.parents[2], wheel, Script(source)
    )
    record.retry_at = time.time() + 900
    record.save(home)
    return home


def wheel_variant(wheel: Path, revision: str) -> Release:
    variant = wheel.parent / revision / wheel.name
    variant.parent.mkdir()
    marker = "cortex/update_marker.py"
    payload = f'REVISION = "{revision}"\n'.encode()
    checksum = base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).rstrip(b"=")
    entry = f"{marker},sha256={checksum.decode()},{len(payload)}\n".encode()
    with ZipFile(wheel) as source, ZipFile(variant, "w") as target:
        (record,) = (
            name for name in source.namelist() if name.endswith(".dist-info/RECORD")
        )
        assert marker not in source.namelist()
        target.writestr(marker, payload)
        for item in source.infolist():
            body = source.read(item)
            target.writestr(item, entry + body if item.filename == record else body)
    return Release(
        wheel=variant,
        checksum=file_digest(variant),
        revision=revision,
        build=wheel_build(variant),
    )


def wheel_build(wheel: Path) -> str:
    # AI: Derive the expected code digest from the artifact, independent of
    # both the scripted revision and the responding process.
    with ZipFile(wheel) as archive:
        return digest(
            {
                name.removeprefix("cortex/"): hashlib.sha256(
                    archive.read(name)
                ).hexdigest()
                for name in archive.namelist()
                if name.startswith("cortex/") and name.endswith(".py")
            }
        )


async def verify_promotion(
    uv: UvTestState, home: Path, host: PluginHost, release: Release
) -> str:
    state = Installation.read(home)
    state.pending = release
    state.save(home)
    requirements = WorkflowRequirements(revision=release.revision, build=release.build)
    async with managed_session(home, host, uv) as current:
        runtime = await require_runtime(current, requirements)
    assert runtime.build and runtime.build == release.build
    assert Installation.read(home).active == release
    return runtime.build


@pytest.mark.integration
@pytest.mark.timeout(180)
async def test_plugin_updates_real_managed_connections(tmp_path: Path) -> None:
    with owned_uv_state(tmp_path) as uv:
        home = prepare_managed(uv)
        working = Installation.read(home).active
        (wheel,) = (uv.base / "built-wheel").glob("*.whl")
        async with managed_session(home, PluginHost.CODEX, uv) as original:
            baseline = WorkflowRequirements(build=LOADED_BUILD)
            initial = await require_runtime(original, baseline)
            assert initial.build and initial.build == wheel_build(working.wheel)
            builds = {initial.build}
            for host, revision in (
                (PluginHost.CLAUDE, "a" * 40),
                (PluginHost.CODEX, "b" * 40),
            ):
                release = wheel_variant(wheel, revision)
                builds.add(await verify_promotion(uv, home, host, release))
                assert await require_runtime(original, baseline) == initial
            await verify_failed_trials(home, wheel, uv)
            assert await require_runtime(original, baseline) == initial
            assert len(builds) == 3
            assert file_digest(working.wheel) == working.checksum


async def verify_failed_trials(home: Path, wheel: Path, uv: UvTestState) -> None:
    previous = Installation.read(home).active
    release = wheel_variant(wheel, "c" * 40)
    required = WorkflowRequirements(revision=previous.revision, build=previous.build)
    for field in ("build", "checksum"):
        state = Installation.read(home)
        state.pending = release.model_copy(update={field: "0" * 64})
        state.save(home)

        async with managed_session(home, PluginHost.CLAUDE, uv) as session:
            runtime = await require_runtime(session, required)

        restored = Installation.read(home)
        assert runtime.revision == previous.revision
        assert restored.active == previous and restored.pending is None
        assert (
            not restored.trying
            and restored.outcome == "startup or compatibility failure"
        )
