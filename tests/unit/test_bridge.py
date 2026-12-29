"""Unit tests for cortex.bridge."""

import asyncio
import subprocess
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import MagicMock, patch

import anyio
import httpx2
import pytest
from fastmcp import FastMCP
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.inbound import (
    MCP_METHOD_HEADER,
    MCP_NAME_HEADER,
    MCP_PROTOCOL_VERSION_HEADER,
)
from mcp.shared.message import ClientMessageMetadata, SessionMessage
from mcp.types import (
    PROTOCOL_VERSION_META_KEY,
    JSONRPCNotification,
    JSONRPCRequest,
    JSONRPCResponse,
    TextContent,
)
from starlette.applications import Starlette

from cortex.bridge import (
    BRIDGE_PORT_DEFAULT,
    CORTEX_BRIDGE_PORT_ENV,
    CORTEX_BRIDGE_URL_ENV,
    DEFAULT_BRIDGE_URL,
    WAIT_TIMEOUT_SECONDS,
    BridgeProtocol,
    cortex_repo_root,
    get_bridge_port,
    get_bridge_url,
    main,
    read_subprocess_stderr,
    require_server_deps,
    run_bridge,
    tcp_connect,
    url_to_host_port,
    wait_for_url,
)


class TestGetBridgeUrl:
    """Tests for get_bridge_url()."""

    def test_returns_default_when_unset(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(CORTEX_BRIDGE_URL_ENV, raising=False)
        assert get_bridge_url() == DEFAULT_BRIDGE_URL

    @pytest.mark.parametrize("raw", ["0", "-1", "65536", "invalid", ""])
    def test_invalid_port_uses_default_url(
        self, monkeypatch: pytest.MonkeyPatch, raw: str
    ) -> None:
        monkeypatch.delenv(CORTEX_BRIDGE_URL_ENV, raising=False)
        monkeypatch.setenv(CORTEX_BRIDGE_PORT_ENV, raw)
        assert get_bridge_url() == DEFAULT_BRIDGE_URL

    def test_returns_env_value_when_set(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(CORTEX_BRIDGE_PORT_ENV, "8123")
        monkeypatch.setenv(CORTEX_BRIDGE_URL_ENV, "http://localhost:9000/mcp")
        assert get_bridge_url() == "http://localhost:9000/mcp"

    def test_strips_whitespace(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(CORTEX_BRIDGE_URL_ENV, "  http://x:8000/mcp  ")
        assert get_bridge_url() == "http://x:8000/mcp"

    def test_returns_default_when_empty_after_strip(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(CORTEX_BRIDGE_URL_ENV, "   ")
        assert get_bridge_url() == DEFAULT_BRIDGE_URL


def test_bridge_uses_child_port_and_inherits_logs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange
    monkeypatch.delenv(CORTEX_BRIDGE_URL_ENV, raising=False)
    monkeypatch.setenv(CORTEX_BRIDGE_PORT_ENV, "8123")
    with (
        patch("cortex.bridge.subprocess.Popen") as spawn,
        patch("cortex.bridge.wait_for_url") as wait,
        patch("cortex.bridge.run_bridge") as run,
    ):
        # Act
        main()

    # Assert
    options = spawn.call_args.kwargs
    assert options["env"][CORTEX_BRIDGE_PORT_ENV] == "8123"
    assert options["stdout"] == subprocess.DEVNULL
    assert options["stderr"] is None
    _ = wait.assert_awaited_once_with("http://127.0.0.1:8123/mcp", spawn.return_value)
    _ = run.assert_awaited_once_with("http://127.0.0.1:8123/mcp")


class TestGetBridgePort:
    """Tests for get_bridge_port()."""

    def test_returns_default_when_unset(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.delenv(CORTEX_BRIDGE_PORT_ENV, raising=False)
        assert get_bridge_port() == BRIDGE_PORT_DEFAULT

    def test_returns_int_when_valid(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(CORTEX_BRIDGE_PORT_ENV, "9000")
        assert get_bridge_port() == 9000

    def test_returns_default_when_invalid(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv(CORTEX_BRIDGE_PORT_ENV, "not-a-number")
        assert get_bridge_port() == BRIDGE_PORT_DEFAULT

    def test_strips_whitespace(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(CORTEX_BRIDGE_PORT_ENV, "  8001  ")
        assert get_bridge_port() == 8001


class TestCortexRepoRoot:
    """Tests for cortex_repo_root()."""

    def test_returns_path_three_levels_above_bridge(self) -> None:
        root = cortex_repo_root()
        assert isinstance(root, Path)
        assert root.is_dir()
        # bridge.py is at src/cortex/bridge.py -> root is repo root
        assert (root / "src" / "cortex" / "bridge.py").exists()


class TestRequireServerDeps:
    """Tests for require_server_deps()."""

    def test_raises_system_exit_when_import_error(self) -> None:
        """When optional deps are missing, require_server_deps raises SystemExit(1)."""
        import builtins

        real_import = builtins.__import__

        def fail_httpx2(
            name: str,
            globals: Mapping[str, object] | None = None,
            locals: Mapping[str, object] | None = None,
            fromlist: Sequence[str] | None = (),
            level: int = 0,
        ) -> object:
            if name == "httpx2":
                raise ImportError("No module named 'httpx2'")
            return real_import(name, globals, locals, fromlist, level)

        with patch("builtins.__import__", side_effect=fail_httpx2):
            with pytest.raises(SystemExit, match="1"):
                require_server_deps()


class TestReadSubprocessStderr:
    """Tests for read_subprocess_stderr()."""

    def test_returns_empty_when_stderr_is_none(self) -> None:
        proc = MagicMock(spec=subprocess.Popen)
        proc.stderr = None
        assert read_subprocess_stderr(proc) == ""

    def test_returns_decoded_stderr_when_read_succeeds(self) -> None:
        proc = MagicMock()
        proc.stderr = MagicMock()
        proc.stderr.flush.return_value = None
        proc.stderr.read.return_value = b"some error"
        result = read_subprocess_stderr(proc)
        assert result == "some error"

    def test_returns_empty_on_exception(self) -> None:
        proc = MagicMock()
        proc.stderr = MagicMock()
        proc.stderr.flush.side_effect = OSError("read failed")
        assert read_subprocess_stderr(proc) == ""


class TestUrlToHostPort:
    """Tests for url_to_host_port()."""

    def test_parses_host_and_port(self) -> None:
        assert url_to_host_port("http://127.0.0.1:8000/mcp") == ("127.0.0.1", 8000)

    def test_default_port_when_omitted(self) -> None:
        # hostname is preserved when present; port defaults to 8000
        assert url_to_host_port("http://localhost/path") == ("localhost", 8000)

    def test_default_host_when_empty(self) -> None:
        host, port = url_to_host_port("http://:9000/")
        assert host == "127.0.0.1"
        assert port == 9000


class TestTcpConnect:
    """Tests for tcp_connect()."""

    def test_returns_true_when_connection_succeeds(self) -> None:
        with patch("socket.create_connection") as mock_create:
            mock_sock = MagicMock()
            mock_create.return_value = mock_sock
            assert tcp_connect("127.0.0.1", 8000) is True
            mock_sock.close.assert_called_once()

    def test_returns_false_on_os_error(self) -> None:
        with patch(
            "socket.create_connection", side_effect=OSError("Connection refused")
        ):
            assert tcp_connect("127.0.0.1", 8000) is False


@pytest.mark.asyncio
class TestWaitForUrl:
    """Tests for wait_for_url()."""

    async def test_raises_runtime_error_when_proc_exits_before_ready(self) -> None:
        proc = MagicMock()
        proc.poll.return_value = 1
        proc.returncode = 1
        proc.stderr = MagicMock()
        proc.stderr.flush.return_value = None
        proc.stderr.read.return_value = b"error"
        with pytest.raises(RuntimeError, match="Cortex subprocess exited"):
            await wait_for_url("http://127.0.0.1:8000/mcp", proc)

    async def test_returns_whentcp_connect_succeeds(self) -> None:
        proc = MagicMock()
        proc.poll.return_value = None
        fut: asyncio.Future[bool] = asyncio.Future()
        fut.set_result(True)
        with patch(
            "cortex.bridge.asyncio.get_event_loop",
            return_value=MagicMock(run_in_executor=MagicMock(return_value=fut)),
        ):
            with patch("cortex.bridge.time.monotonic", return_value=1.0):
                await wait_for_url("http://127.0.0.1:8000/mcp", proc)

    async def test_raises_runtime_error_when_server_not_ready_in_time(self) -> None:
        proc = MagicMock()
        proc.poll.return_value = None
        proc.stderr = MagicMock()
        proc.stderr.flush.return_value = None
        proc.stderr.read.return_value = b"cortex stderr output"
        fut: asyncio.Future[bool] = asyncio.Future()
        fut.set_result(False)
        call_count = 0

        def monotonic_side_effect() -> float:
            nonlocal call_count
            call_count += 1
            return 0.0 if call_count == 1 else 0.5 + WAIT_TIMEOUT_SECONDS

        with patch(
            "cortex.bridge.asyncio.get_event_loop",
            return_value=MagicMock(run_in_executor=MagicMock(return_value=fut)),
        ):
            with patch(
                "cortex.bridge.time.monotonic",
                side_effect=monotonic_side_effect,
            ):
                with pytest.raises(RuntimeError, match="did not become ready in time"):
                    await wait_for_url("http://127.0.0.1:8000/mcp", proc)

    async def test_timeout_error_includes_stderr_when_proc_exited(self) -> None:
        proc = MagicMock()
        proc.poll.side_effect = [None, 1]
        stderr_mock = MagicMock()
        stderr_mock.flush.return_value = None
        stderr_mock.read.return_value = b"subprocess error"
        proc.stderr = stderr_mock
        fut: asyncio.Future[bool] = asyncio.Future()
        fut.set_result(False)
        call_count = 0

        def monotonic_side_effect() -> float:
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                return 0.0
            return 0.5 + WAIT_TIMEOUT_SECONDS

        with patch(
            "cortex.bridge.asyncio.get_event_loop",
            return_value=MagicMock(run_in_executor=MagicMock(return_value=fut)),
        ):
            with patch(
                "cortex.bridge.time.monotonic",
                side_effect=monotonic_side_effect,
            ):
                with pytest.raises(RuntimeError, match="did not become ready in time"):
                    await wait_for_url("http://127.0.0.1:8000/mcp", proc)


def test_legacy_http_headers_use_negotiated_version() -> None:
    protocol = BridgeProtocol()
    initialize = SessionMessage(
        JSONRPCRequest(
            jsonrpc="2.0",
            id=1,
            method="initialize",
            params={"protocolVersion": "2025-11-25"},
        )
    )
    assert protocol.for_http(initialize).metadata is None
    protocol.observe_http_response(
        SessionMessage(
            JSONRPCResponse(
                jsonrpc="2.0", id=1, result={"protocolVersion": "2025-06-18"}
            )
        )
    )
    initialized = SessionMessage(
        JSONRPCNotification(jsonrpc="2.0", method="notifications/initialized")
    )
    metadata = protocol.for_http(initialized).metadata
    assert isinstance(metadata, ClientMessageMetadata)
    assert metadata.headers == {MCP_PROTOCOL_VERSION_HEADER: "2025-06-18"}


def test_modern_http_headers_mirror_stdio_routing() -> None:
    request = JSONRPCRequest(
        jsonrpc="2.0",
        id=1,
        method="tools/call",
        params={
            "_meta": {PROTOCOL_VERSION_META_KEY: "2026-07-28"},
            "name": "session",
        },
    )
    outgoing = BridgeProtocol().for_http(SessionMessage(request))
    assert outgoing.message == request
    assert isinstance(outgoing.metadata, ClientMessageMetadata)
    assert outgoing.metadata.headers == {
        MCP_PROTOCOL_VERSION_HEADER: "2026-07-28",
        MCP_METHOD_HEADER: "tools/call",
        MCP_NAME_HEADER: "session",
    }


@asynccontextmanager
async def _bridge_client(app: Starlette) -> AsyncGenerator[ClientSession]:
    send_to_bridge, bridge_read = anyio.create_memory_object_stream[SessionMessage](0)
    bridge_write, read_from_bridge = anyio.create_memory_object_stream[SessionMessage](
        0
    )

    @asynccontextmanager
    async def stdio() -> AsyncGenerator[object]:
        yield bridge_read, bridge_write

    @asynccontextmanager
    async def transport(url: str) -> AsyncGenerator[object]:
        async with httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app)
        ) as client:
            async with streamable_http_client(url, http_client=client) as streams:
                yield streams

    with (
        patch("mcp.server.stdio.stdio_server", stdio),
        patch("mcp.client.streamable_http.streamable_http_client", transport),
        anyio.fail_after(10),
    ):
        async with anyio.create_task_group() as tasks:
            _ = tasks.start_soon(run_bridge, "http://localhost/mcp")
            async with send_to_bridge, read_from_bridge:
                async with ClientSession(read_from_bridge, send_to_bridge) as session:
                    yield session


@pytest.mark.parametrize("legacy", [True, False])
async def test_http_bridge_roundtrip_and_shutdown(legacy: bool) -> None:
    """Exercise the SDK HTTP transport without opening a network listener."""
    server = FastMCP("bridge-smoke")

    def echo(text: str) -> str:
        return text

    _ = server.add_tool(echo)
    app = server.http_app(json_response=True)
    async with app.router.lifespan_context(app), _bridge_client(app) as session:
        if legacy:
            _ = await session.initialize()
        else:
            _ = await session.discover()
        result = await session.call_tool("echo", {"text": "bridge verified"})
        assert not result.is_error
        assert any(
            isinstance(item, TextContent) and item.text == "bridge verified"
            for item in result.content
        )
