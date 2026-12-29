#!/usr/bin/env python3
"""Stdio to Streamable HTTP bridge for Cortex MCP.

Runs Cortex with streamable-http transport and proxies between an MCP
client (stdio) and Cortex (HTTP) so the user keeps a single on/off switch
in their client while Cortex handles requests concurrently over HTTP.

Requires: uv sync --extra server (or pip install cortex[server]).
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
import time
from collections.abc import AsyncIterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, cast

import anyio
from mcp.shared.inbound import (
    MCP_METHOD_HEADER,
    MCP_NAME_HEADER,
    MCP_PROTOCOL_VERSION_HEADER,
    NAME_BEARING_METHODS,
    encode_header_value,
)
from mcp.shared.message import ClientMessageMetadata, SessionMessage
from mcp.types import (
    PROTOCOL_VERSION_META_KEY,
    JSONRPCRequest,
    JSONRPCResponse,
    RequestId,
)

from cortex.transport_config import get_port

logging.basicConfig(
    level=logging.WARNING,
    format="%(name)s %(levelname)s %(message)s",
)
logger = logging.getLogger(__name__)

# Default URL for Cortex streamable-http (must match port/host used by subprocess)
BRIDGE_PORT_DEFAULT = 8000
DEFAULT_BRIDGE_URL = f"http://127.0.0.1:{BRIDGE_PORT_DEFAULT}/mcp"
CORTEX_BRIDGE_URL_ENV = "CORTEX_BRIDGE_URL"
CORTEX_BRIDGE_PORT_ENV = "CORTEX_MCP_PORT"
WAIT_TIMEOUT_SECONDS = 30
WAIT_POLL_INTERVAL_SECONDS = 0.25


def get_bridge_url() -> str:
    override = os.environ.get(CORTEX_BRIDGE_URL_ENV, "").strip()
    return override or f"http://127.0.0.1:{get_bridge_port()}/mcp"


def get_bridge_port() -> int:
    port = get_port()
    return port if port is not None and 0 < port <= 65535 else BRIDGE_PORT_DEFAULT


def cortex_repo_root() -> Path:
    """Return Cortex repo root (parent of src/)."""
    # bridge.py is at src/cortex/bridge.py
    return Path(__file__).resolve().parent.parent.parent


def require_server_deps() -> None:
    try:
        import httpx2
        from mcp.client import streamable_http

        _ = (httpx2, streamable_http)
    except ImportError as e:
        print(
            "Bridge requires server extra. Install with: uv sync --extra server",
            file=sys.stderr,
        )
        raise SystemExit(1) from e


def _start_cortex_subprocess(port: int) -> subprocess.Popen[bytes]:
    env = os.environ.copy()
    env["CORTEX_MCP_TRANSPORT"] = "streamable-http"
    env["CORTEX_MCP_PORT"] = str(port)
    cmd = [sys.executable, "-m", "cortex.main"]
    # AI: The HTTP child needs the launch workspace when no roots are sent.
    cwd = Path.cwd()
    return subprocess.Popen(
        cmd,
        env=env,
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        # AI: Keep stdout for MCP frames and let the host drain child diagnostics.
        stdout=subprocess.DEVNULL,
        stderr=None,
    )


def read_subprocess_stderr(proc: subprocess.Popen[bytes]) -> str:
    """Read captured diagnostics only after a child with piped stderr exits."""
    if proc.stderr is None:
        return ""
    try:
        proc.stderr.flush()
        return proc.stderr.read().decode("utf-8", errors="replace")
    except (OSError, ValueError):
        return ""


def url_to_host_port(url: str) -> tuple[str, int]:
    """Parse URL and return (host, port). Default port 8000."""
    from urllib.parse import urlparse

    parsed = urlparse(url)
    host = parsed.hostname or "127.0.0.1"
    port = parsed.port if parsed.port is not None else BRIDGE_PORT_DEFAULT
    return host, port


def tcp_connect(host: str, port: int) -> bool:
    """Try to open a TCP connection to host:port; return True if successful."""
    import socket

    sock = None
    try:
        sock = socket.create_connection((host, port), timeout=2)
        return True
    except OSError:
        return False
    finally:
        if sock is not None:
            sock.close()


async def wait_for_url(url: str, proc: subprocess.Popen[bytes]) -> None:
    """Wait until the server accepts TCP connections on the URL's host:port."""
    host, port = url_to_host_port(url)
    deadline = time.monotonic() + WAIT_TIMEOUT_SECONDS
    loop = asyncio.get_event_loop()
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            stderr = read_subprocess_stderr(proc)
            msg = (
                f"Bridge: Cortex subprocess exited with {proc.returncode} before "
                f"server was ready. stderr:\n{stderr or 'see host logs'}"
            )
            raise RuntimeError(msg)
        try:
            if await asyncio.wait_for(
                loop.run_in_executor(None, tcp_connect, host, port),
                timeout=2.5,
            ):
                return
        except (TimeoutError, OSError):
            pass
        await anyio.sleep(WAIT_POLL_INTERVAL_SECONDS)
    # Only read stderr if process exited (otherwise read would block)
    stderr = read_subprocess_stderr(proc) if proc.poll() is not None else ""
    extra = (
        f" Cortex stderr:\n{stderr}"
        if stderr
        else " (install server deps: uv sync --extra server)"
    )
    raise RuntimeError(f"Bridge: server at {url} did not become ready in time.{extra}")


class _MessageWriter(Protocol):
    async def send(self, message: SessionMessage, /) -> None: ...


@dataclass
class BridgeProtocol:
    initialize_id: RequestId | None = None
    legacy_version: str | None = None

    def observe_http_response(self, message: SessionMessage) -> None:
        response = message.message
        if isinstance(response, JSONRPCResponse) and response.id == self.initialize_id:
            self.initialize_id = None
            version = response.result.get("protocolVersion")
            if isinstance(version, str):
                self.legacy_version = version

    def for_http(self, message: SessionMessage) -> SessionMessage:
        request = message.message
        headers: dict[str, str] = {}
        if isinstance(request, JSONRPCRequest):
            if request.method == "initialize":
                self.initialize_id = request.id
                self.legacy_version = None
                return message
            params = request.params or {}
            meta = params.get("_meta")
            version = (
                cast(Mapping[str, object], meta).get(PROTOCOL_VERSION_META_KEY)
                if isinstance(meta, Mapping)
                else None
            )
            if isinstance(version, str):
                # AI: Modern HTTP mirrors the stdio request envelope into routing headers.
                headers[MCP_PROTOCOL_VERSION_HEADER] = version
                headers[MCP_METHOD_HEADER] = request.method
                name_key = NAME_BEARING_METHODS.get(request.method)
                name = params.get(name_key) if name_key is not None else None
                if isinstance(name, str):
                    headers[MCP_NAME_HEADER] = encode_header_value(name)
        if not headers and self.legacy_version is not None:
            # AI: The bridge forwards frames without an SDK ClientSession to stamp them.
            headers[MCP_PROTOCOL_VERSION_HEADER] = self.legacy_version
        if not headers:
            return message
        return SessionMessage(request, ClientMessageMetadata(headers=headers))


async def _forward_stdio_to_http(
    stdio_read: AsyncIterable[SessionMessage | Exception],
    http_write: _MessageWriter,
    protocol: BridgeProtocol,
) -> None:
    async for msg in stdio_read:
        if isinstance(msg, SessionMessage):
            await http_write.send(protocol.for_http(msg))


async def _forward_http_to_stdio(
    http_read: AsyncIterable[SessionMessage | Exception],
    stdio_write: _MessageWriter,
    protocol: BridgeProtocol,
) -> None:
    async for msg in http_read:
        if isinstance(msg, SessionMessage):
            protocol.observe_http_response(msg)
            await stdio_write.send(msg)
        else:
            logger.warning(
                "Dropping non-SessionMessage from HTTP: %s",
                type(msg).__name__,
            )


async def run_bridge(url: str) -> None:
    from mcp.client.streamable_http import streamable_http_client
    from mcp.server.stdio import stdio_server

    async with (
        stdio_server() as (stdio_read, stdio_write),
        streamable_http_client(url) as (http_read, http_write),
        stdio_write,
        http_write,
        anyio.create_task_group() as tg,
    ):
        protocol = BridgeProtocol()
        _ = tg.start_soon(_forward_http_to_stdio, http_read, stdio_write, protocol)
        await _forward_stdio_to_http(stdio_read, http_write, protocol)
        # AI: A legacy HTTP event stream may still be open when the stdio client exits.
        tg.cancel_scope.cancel()


async def _main(port: int, url: str, proc: subprocess.Popen[bytes]) -> None:
    await wait_for_url(url, proc)
    try:
        await run_bridge(url)
    finally:
        proc.terminate()
        try:
            _ = proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            _ = proc.wait()


def main() -> None:
    require_server_deps()
    port = get_bridge_port()
    url = get_bridge_url()
    proc = _start_cortex_subprocess(port)
    try:

        async def _entry() -> None:
            await _main(port, url, proc)

        anyio.run(_entry)
    except KeyboardInterrupt:
        logger.info("Bridge interrupted")
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                _ = proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                _ = proc.wait()


if __name__ == "__main__":
    main()
