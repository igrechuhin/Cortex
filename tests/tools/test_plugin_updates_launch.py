"""Verify the actual host startup boundary and recovery from interrupted trials."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from unittest.mock import AsyncMock, patch

import anyio
import pytest
from mcp import StdioServerParameters
from mcp.shared.message import SessionMessage
from mcp.types import (
    JSONRPCNotification,
    JSONRPCRequest,
    JSONRPCResponse,
    ReadResourceResult,
    TextResourceContents,
)

from cortex.discovery.published_inventory import published_tool_names
from cortex.setup.updates import deployment
from cortex.setup.updates.__main__ import update_cli
from cortex.setup.updates.activation import checked_wheel, open_release, select_launch
from cortex.setup.updates.scheduler import installation_lock
from cortex.setup.updates.server import run_installed
from cortex.setup.updates.state import Installation, Release, set_paused
from cortex.setup.updates.transport import (
    forward_messages,
    parameters,
    probe_connection,
    serve_managed,
)
from cortex.tools.session.connection_health import health_check
from cortex.tools.session.connection_models import MCPHealthCheckResponse
from cortex.tools.session.readiness_capabilities import Capabilities
from cortex.tools.session.runtime_build import LOADED_BUILD
from cortex.tools.session.runtime_capabilities import runtime_evidence
from cortex.workflow_client import HEALTH_URI
from tests.tools.test_plugin_updates import Setup


@pytest.fixture
def trial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    setup = Setup(tmp_path.resolve(), monkeypatch)
    state = setup.bind()
    state.pending = state.active.model_copy(
        update={"revision": setup.git.remote, "build": LOADED_BUILD}
    )
    state.save(setup.home)
    return setup.home


async def connect_release(release: Release) -> Release:
    _ = checked_wheel(release)
    return release


async def test_plugin_updates_interruption_before_promotion(trial: Path) -> None:
    state = Installation.read(trial)
    assert select_launch(trial, state) == state.pending

    selected = await open_release(trial, connect_release)

    assert selected == state.active
    recovered = Installation.read(trial)
    assert not recovered.trying and recovered.pending is None
    assert recovered.outcome == "interrupted launch"


async def test_plugin_updates_pause_and_simultaneous_start(trial: Path) -> None:
    state = Installation.read(trial)
    set_paused(trial, True)
    assert await open_release(trial, connect_release) == state.active
    set_paused(trial, False)
    with installation_lock(trial):
        assert await open_release(trial, connect_release) == state.active
    assert await open_release(trial, connect_release) == state.pending
    assert Installation.read(trial).previous == state.active


@pytest.mark.parametrize("after", [False, True])
async def test_plugin_updates_start_failure(trial: Path, after: bool) -> None:
    state = Installation.read(trial)
    if after:
        assert await open_release(trial, connect_release) == state.pending

    async def start(release: Release) -> Release:
        if release.revision:
            raise RuntimeError("private startup details")
        return release

    assert await open_release(trial, start) == state.active
    final = Installation.read(trial)
    assert final.active == state.active
    assert final.pending is None and not final.trying
    assert final.outcome == "startup or compatibility failure"
    with pytest.raises(ValueError):
        _ = checked_wheel(final.active.model_copy(update={"checksum": "1" * 64}))


async def healthy_response(revision: str | None, legacy: bool) -> SessionMessage:
    capabilities = await Capabilities.inspect()
    capabilities.tools = set(published_tool_names())
    report = MCPHealthCheckResponse.model_validate_json(await health_check())
    report.runtime = runtime_evidence(capabilities)
    report.runtime.revision = revision
    if legacy:
        report.runtime = None
    content = TextResourceContents.model_validate(
        {"uri": HEALTH_URI, "text": report.model_dump_json()}
    )
    result = ReadResourceResult(contents=[content])
    return SessionMessage(
        JSONRPCResponse(
            jsonrpc="2.0", id="update", result=result.model_dump(mode="json")
        )
    )


@pytest.mark.parametrize(
    "fault", ["legacy", "revision", "transport", "wrong-id", "build"]
)
async def test_plugin_updates_incompatible_reply(trial: Path, fault: str) -> None:
    candidate = Installation.read(trial).pending
    assert candidate
    reply = await healthy_response(
        "1" * 40 if fault == "revision" else candidate.revision, fault == "legacy"
    )
    reader = AsyncMock()
    reader.receive.return_value = reply
    if fault == "transport":
        reader.receive.return_value = OSError("timeout")
    if fault == "wrong-id":
        reader.receive.return_value = SessionMessage(
            JSONRPCResponse(jsonrpc="2.0", id=1, result={})
        )
    if fault == "build":
        candidate = candidate.model_copy(update={"build": None})

    with pytest.raises((RuntimeError, ValueError, OSError)):
        await probe_connection(reader, AsyncMock(), candidate)


def test_plugin_updates_loaded_identity(
    trial: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidate = Installation.read(trial).pending
    assert candidate and candidate.revision
    monkeypatch.setattr(deployment, "current", None)
    with patch("cortex.setup.updates.server.main") as start:
        run_installed(trial, candidate.revision)
        start.assert_called_once()
    report = MCPHealthCheckResponse.model_validate_json(asyncio.run(health_check()))
    assert report.runtime and report.runtime.revision == candidate.revision
    assert report.updates and report.updates.pending == candidate.revision
    assert str(trial) not in report.updates.model_dump_json()
    with pytest.raises(ValueError):
        run_installed(trial, "9" * 40)
    assert parameters(trial, candidate).args[-2:] == [str(trial), candidate.revision]


def test_plugin_updates_cli(trial: Path, capsys: pytest.CaptureFixture[str]) -> None:
    options = ["--home", str(trial)]
    update_cli([*options, "pause"])
    assert (trial / "paused").exists()
    update_cli([*options, "resume"])
    assert not (trial / "paused").exists()
    update_cli([*options, "status"])
    assert "pending" in capsys.readouterr().out
    with patch("os.execvp") as launch:
        update_cli([*options, "start", "claude"])
        assert launch.call_args.args[1][-2:] == ["cortex.setup.plugin_start", "claude"]
    module = "cortex.setup.updates.__main__."
    with patch(module + "run_update") as check:
        update_cli([*options, "check"])
        check.assert_called_once()
    with patch(module + "serve_managed") as serve:
        _ = update_cli([*options, "serve", "codex"])
        _ = serve.assert_awaited_once_with(trial)
    with patch(module + "bind_installation") as bind:
        update_cli(
            [*options, "setup", "--source", "a", "--package", "b", "--bootstrap", "c"]
        )
        bind.assert_called_once()
    with pytest.raises(ValueError):
        update_cli(["--home", "project", "pause"])


def pipe(
    *frames: SessionMessage | Exception,
) -> tuple[anyio.abc.ObjectReceiveStream[SessionMessage | Exception], AsyncMock]:
    sender, reader = anyio.create_memory_object_stream[SessionMessage | Exception](10)
    for frame in frames:
        sender.send_nowait(frame)
    sender.close()
    return reader, AsyncMock()


async def test_plugin_updates_relay_same_child(trial: Path) -> None:
    hello = SessionMessage(JSONRPCRequest(jsonrpc="2.0", method="initialize", id=1))
    response = SessionMessage(JSONRPCResponse(jsonrpc="2.0", result={}, id=1))
    ready = SessionMessage(
        JSONRPCNotification(jsonrpc="2.0", method="notifications/initialized")
    )
    request = SessionMessage(JSONRPCRequest(jsonrpc="2.0", method="tools/list", id=2))
    host = pipe(hello, ready, request)
    child = pipe(response, await healthy_response("f" * 40, False))
    module = "cortex.setup.updates.transport."

    with (
        patch(module + "stdio_server") as server,
        patch(module + "stdio_client") as client,
    ):
        server.return_value.__aenter__.return_value = host
        client.return_value.__aenter__.return_value = child
        await serve_managed(trial)

    host[1].send.assert_awaited_once_with(response)
    assert child[1].send.await_count == 4
    child[1].send.assert_awaited_with(request)
    assert Installation.read(trial).active.revision == "f" * 40


async def test_plugin_updates_protocol_errors(trial: Path) -> None:
    broken = pipe(ValueError())
    with pytest.raises(ValueError):
        await forward_messages(*broken)
    for frame in (
        ValueError(),
        SessionMessage(JSONRPCNotification(jsonrpc="2.0", method="invalid")),
    ):
        with patch("cortex.setup.updates.transport.stdio_server") as server:
            server.return_value.__aenter__.return_value = pipe(frame)
            with pytest.raises(ValueError):
                await serve_managed(trial)


type _Pipe = tuple[anyio.abc.ObjectReceiveStream[SessionMessage | Exception], AsyncMock]


@pytest.mark.parametrize("fault", ["initialize", "health", "pause"])
async def test_plugin_updates_rejected_child_closes_before_fallback(
    trial: Path, fault: str
) -> None:
    initial = Installation.read(trial)
    hello = SessionMessage(JSONRPCRequest(jsonrpc="2.0", method="initialize", id=1))
    response = SessionMessage(JSONRPCResponse(jsonrpc="2.0", result={}, id=1))
    events: list[str] = []

    client = partial(scripted_child, trial, response, fault, events)
    module = "cortex.setup.updates.transport."
    with (
        patch(module + "stdio_server") as server,
        patch(module + "stdio_client", client),
    ):
        server.return_value.__aenter__.return_value = pipe(hello)
        await serve_managed(trial)

    assert events == [
        "open candidate",
        "close candidate",
        "open original",
        "close original",
    ]
    assert Installation.read(trial).active == initial.active
    assert checked_wheel(initial.active) == initial.active.wheel.as_uri()


@asynccontextmanager
async def scripted_child(
    trial: Path,
    response: SessionMessage,
    fault: str,
    events: list[str],
    params: StdioServerParameters,
) -> AsyncIterator[_Pipe]:
    managed = "cortex.setup.updates.server" in params.args
    name = "candidate" if managed else "original"
    with anyio.CancelScope():
        events.append("open " + name)
        try:
            yield (
                await scripted_stdio(trial, response, fault)
                if managed
                else pipe(response)
            )
        finally:
            events.append("close " + name)


async def scripted_stdio(home: Path, response: SessionMessage, fault: str) -> _Pipe:
    if fault == "initialize":
        return pipe(OSError("unavailable"))
    if fault == "pause":
        set_paused(home, True)
    return pipe(response, await healthy_response("f" * 40, fault == "health"))
