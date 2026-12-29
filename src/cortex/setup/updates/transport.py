"""Inspect the exact child serving this host before allowing normal traffic."""

import asyncio
import os
from collections.abc import AsyncIterable
from contextlib import AsyncExitStack
from pathlib import Path
from typing import NamedTuple, Protocol

import anyio
from mcp import StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.stdio import stdio_server
from mcp.shared.message import SessionMessage
from mcp.types import (
    JSONRPCNotification,
    JSONRPCRequest,
    JSONRPCResponse,
    ReadResourceResult,
)

from cortex.setup.plugin_verification import check_plugin_runtime
from cortex.workflow_client import HEALTH_URI, checked_health

from .activation import checked_wheel, open_release
from .state import Release


class _Reader(Protocol):
    async def receive(self) -> SessionMessage | Exception: ...


class _Writer(Protocol):
    async def send(self, item: SessionMessage, /) -> None: ...


class _Child(NamedTuple):
    reader: AsyncIterable[SessionMessage | Exception]
    writer: _Writer
    response: SessionMessage
    initialized: bool


def launch_command(release: Release, hook: str | None = None) -> list[str]:
    args = ["uv", "tool", "run", "--from", checked_wheel(release), "python", "-I", "-m"]
    return args + (
        ["cortex.setup.plugin_start", hook] if hook else ["cortex.setup.plugin_server"]
    )


async def _response(reader: _Reader, expected: str | int) -> JSONRPCResponse:
    frame = await reader.receive()
    if isinstance(frame, Exception):
        raise frame
    message = frame.message
    if not isinstance(message, JSONRPCResponse) or message.id != expected:
        raise ValueError("Unexpected startup reply")
    return message


async def probe_connection(reader: _Reader, writer: _Writer, release: Release) -> None:
    if not release.build:
        raise ValueError("Missing build")
    initialized = JSONRPCNotification(jsonrpc="2.0", method="notifications/initialized")
    await writer.send(SessionMessage(initialized))
    request = JSONRPCRequest(
        jsonrpc="2.0", id="update", method="resources/read", params={"uri": HEALTH_URI}
    )
    await writer.send(SessionMessage(request))
    reply = await _response(reader, request.id)
    runtime = checked_health(ReadResourceResult.model_validate(reply.result))
    check_plugin_runtime(release.build, runtime)
    if runtime.revision != release.revision:
        raise ValueError("Wrong loaded revision")


def parameters(home: Path, release: Release) -> StdioServerParameters:
    command, *args = launch_command(release)
    environment = dict(os.environ)
    if release.revision:
        args[-1:] = ["cortex.setup.updates.server", str(home), release.revision]
    environment.update(
        CORTEX_NATIVE_WORKFLOWS="1", UV_NO_CONFIG="1", CORTEX_SKIP_SYNAPSE_UPDATE="1"
    )
    return StdioServerParameters(
        command=command, args=args, env=environment, cwd=Path.cwd()
    )


async def _connect(
    stack: AsyncExitStack, home: Path, hello: JSONRPCRequest, release: Release
) -> _Child:
    reader, writer = await stack.enter_async_context(
        stdio_client(parameters(home, release))
    )
    async with asyncio.timeout(30):
        await writer.send(SessionMessage(hello))
        response = await _response(reader, hello.id)
        if release.revision:
            await probe_connection(reader, writer, release)
    return _Child(reader, writer, SessionMessage(response), bool(release.revision))


async def forward_messages(
    source: AsyncIterable[SessionMessage | Exception],
    sink: _Writer,
    initialized: bool = False,
) -> None:
    async for packet in source:
        if isinstance(packet, Exception):
            raise packet
        message = packet.message
        if (
            initialized
            and isinstance(message, JSONRPCNotification)
            and message.method == "notifications/initialized"
        ):
            # AI: The guarded probe already sent this notification on the same pipe.
            initialized = False
            continue
        await sink.send(packet)


async def serve_managed(home: Path) -> None:
    async with stdio_server() as (reader, writer), AsyncExitStack() as stack:
        first = await reader.receive()
        if isinstance(first, Exception):
            raise first
        hello = first.message
        if not isinstance(hello, JSONRPCRequest) or hello.method != "initialize":
            raise ValueError("Expected host initialize")

        async def connect(release: Release) -> _Child:
            return await _connect(stack, home, hello, release)

        # AI: Only child contexts belong here. Closing the stack before a retry
        # must preserve the host transport and unwind AnyIO scopes in LIFO order.
        child = await open_release(home, connect, discard=stack.aclose)
        await writer.send(child.response)
        async with anyio.create_task_group() as tasks:
            _ = tasks.start_soon(forward_messages, child.reader, writer)
            await forward_messages(reader, child.writer, child.initialized)
            tasks.cancel_scope.cancel()
