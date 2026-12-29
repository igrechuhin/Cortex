"""
Unit tests for main.py error handling.

Tests the comprehensive error handling for MCP server connection issues,
including BaseExceptionGroup, anyio.BrokenResourceError,
anyio.ClosedResourceError, and other connection-related exceptions.
"""

import asyncio
from builtins import BaseExceptionGroup
from unittest.mock import MagicMock, patch

import anyio
import pytest

from cortex.main import main


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_help_exits_before_startup(
    flag: str, capsys: pytest.CaptureFixture[str]
) -> None:
    # Arrange
    with (
        patch("sys.argv", ["cortex", flag]),
        patch.dict("os.environ", {"CORTEX_DEV": "1", "CORTEX_AUTO_RESTART": "1"}),
        patch("cortex.main.subprocess.call") as spawn,
        patch("cortex.main.mcp.run") as run,
    ):
        # Act
        main()

    # Assert
    output = capsys.readouterr()
    assert output.out == ""
    assert "Usage: cortex" in output.err
    spawn.assert_not_called()
    run.assert_not_called()


@patch("cortex.main.get_effective_transport", return_value="stdio")
class TestMainErrorHandling:
    """Tests for main() error handling paths."""

    @patch("cortex.main.mcp")
    def test_keyboard_interrupt_handling(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that KeyboardInterrupt is handled gracefully."""
        # Arrange
        mock_mcp.run.side_effect = KeyboardInterrupt()

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 0
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_broken_pipe_error_handling(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that BrokenPipeError is handled gracefully."""
        # Arrange
        mock_mcp.run.side_effect = BrokenPipeError("Broken pipe")

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 0
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_anyio_broken_resource_error_handling(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that anyio.BrokenResourceError is handled gracefully."""
        # Arrange
        mock_mcp.run.side_effect = anyio.BrokenResourceError("Resource broken")

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 0
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_anyio_closed_resource_error_handling(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that anyio.ClosedResourceError (send on closed stream) is handled gracefully."""
        # Arrange
        mock_mcp.run.side_effect = anyio.ClosedResourceError()

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 0
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_base_exception_group_with_broken_resource_error(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that BaseExceptionGroup containing BrokenResourceError is
        handled gracefully."""
        # Arrange
        broken_resource_error = anyio.BrokenResourceError("Resource broken")
        exception_group = BaseExceptionGroup(
            "unhandled errors in a TaskGroup", [broken_resource_error]
        )
        mock_mcp.run.side_effect = exception_group

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 0
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_base_exception_group_with_closed_resource_error(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that BaseExceptionGroup containing ClosedResourceError exits gracefully."""
        # Arrange
        closed_resource_error = anyio.ClosedResourceError()
        exception_group = BaseExceptionGroup(
            "unhandled errors in a TaskGroup", [closed_resource_error]
        )
        mock_mcp.run.side_effect = exception_group

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 0
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_base_exception_group_with_cancelled_error(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that BaseExceptionGroup containing CancelledError exits gracefully."""
        # Arrange - task cancellation often means client disconnect or timeout
        cancelled_error = asyncio.CancelledError()
        exception_group = BaseExceptionGroup(
            "unhandled errors in a TaskGroup", [cancelled_error]
        )
        mock_mcp.run.side_effect = exception_group

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 0
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_base_exception_group_with_other_exceptions(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that BaseExceptionGroup with non-connection errors exits with code 1."""
        # Arrange
        other_error = ValueError("Some other error")
        exception_group = BaseExceptionGroup(
            "unhandled errors in a TaskGroup", [other_error]
        )
        mock_mcp.run.side_effect = exception_group

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 1
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_base_exception_group_with_mixed_exceptions(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that BaseExceptionGroup with BrokenResourceError exits
        gracefully even with other exceptions."""
        # Arrange
        broken_resource_error = anyio.BrokenResourceError("Resource broken")
        other_error = ValueError("Some other error")
        exception_group = BaseExceptionGroup(
            "unhandled errors in a TaskGroup", [broken_resource_error, other_error]
        )
        mock_mcp.run.side_effect = exception_group

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert (
            exc_info.value.code == 0
        )  # Should exit gracefully if BrokenResourceError found  # noqa: E501
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_base_exception_group_with_connection_reset_error(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that BaseExceptionGroup containing ConnectionResetError is
        handled gracefully."""
        # Arrange
        connection_reset_error = ConnectionResetError("Connection reset by peer")
        exception_group = BaseExceptionGroup(
            "unhandled errors in a TaskGroup", [connection_reset_error]
        )
        mock_mcp.run.side_effect = exception_group

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 0
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_base_exception_group_with_mcp_connection_closed(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that TaskGroup error with MCP -32000 Connection closed is
        treated as a graceful disconnect (exit 0) so the auto-restart loop
        can recover. A client disconnecting while tools are in-flight should
        not permanently kill the server."""
        # Arrange - e.g. when fix_markdown_lint completes after client disconnected
        connection_closed_error = RuntimeError("MCP error -32000: Connection closed")
        exception_group = BaseExceptionGroup(
            "unhandled errors in a TaskGroup (1 sub-exception)",
            [connection_closed_error],
        )
        mock_mcp.run.side_effect = exception_group

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert - graceful shutdown; exit 0 (is_connection_error recognises this)
        assert exc_info.value.code == 0
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_base_exception_group_with_nested_group(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that nested BaseExceptionGroup with connection error is
        handled gracefully."""
        # Arrange
        broken_resource_error = anyio.BrokenResourceError("Resource broken")
        inner_group = BaseExceptionGroup("inner", [broken_resource_error])
        outer_group = BaseExceptionGroup("outer", [inner_group])
        mock_mcp.run.side_effect = outer_group

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 0
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_connection_error_handling(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that ConnectionError exits with code 1."""
        # Arrange
        mock_mcp.run.side_effect = ConnectionError("Connection failed")

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 1
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_oserror_broken_pipe_handling(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that OSError with 'Broken pipe' message exits gracefully."""
        # Arrange
        mock_mcp.run.side_effect = OSError("Broken pipe")

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 0
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_oserror_connection_reset_handling(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that OSError with 'Connection reset' message exits gracefully."""
        # Arrange
        mock_mcp.run.side_effect = OSError("Connection reset by peer")

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 0
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_oserror_other_handling(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that other OSError exits with code 1."""
        # Arrange
        mock_mcp.run.side_effect = OSError("Permission denied")

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 1
        mock_mcp.run.assert_called_once_with(transport="stdio")

    @patch("cortex.main.mcp")
    def test_unexpected_exception_handling(
        self, mock_mcp: MagicMock, mock_get_transport: MagicMock
    ) -> None:
        """Test that unexpected exceptions exit with code 1."""
        # Arrange
        mock_mcp.run.side_effect = ValueError("Unexpected error")

        # Act
        with pytest.raises(SystemExit) as exc_info:
            main()

        # Assert
        assert exc_info.value.code == 1
        mock_mcp.run.assert_called_once_with(transport="stdio")


class TestMainTransportSelection:
    """Tests for main() transport selection (stdio vs sse vs streamable-http)."""

    @patch("cortex.main.get_effective_transport", return_value="sse")
    @patch("cortex.main.mcp")
    def test_main_exits_when_http_deps_missing_for_sse(
        self, mock_mcp: MagicMock, _mock_get_transport: MagicMock
    ) -> None:
        """Test that main() exits with code 1 when SSE is requested but deps missing."""
        import builtins
        from collections.abc import Mapping, Sequence

        real_import = builtins.__import__

        def fake_import(
            name: str,
            globals: Mapping[str, object] | None = None,
            locals: Mapping[str, object] | None = None,
            fromlist: Sequence[str] | None = None,
            level: int = 0,
        ) -> object:
            if name in ("starlette", "uvicorn"):
                raise ImportError(f"No module named '{name}'")
            return real_import(
                name, globals, locals, fromlist if fromlist is not None else (), level
            )

        with patch.object(builtins, "__import__", side_effect=fake_import):
            with pytest.raises(SystemExit) as exc_info:
                main()
        assert exc_info.value.code == 1
        mock_mcp.run.assert_not_called()

    @patch("cortex.main.get_effective_transport", return_value="sse")
    @patch("cortex.main.mcp")
    def test_main_uses_sse_transport_when_configured(
        self, mock_mcp: MagicMock, _mock_get_transport: MagicMock
    ) -> None:
        """Test that main() calls mcp.run with explicit host/port for SSE."""
        mock_mcp.run.side_effect = KeyboardInterrupt()
        with pytest.raises(SystemExit) as exc_info:
            main()
        assert exc_info.value.code == 0
        mock_mcp.run.assert_called_once_with(
            transport="sse", host="127.0.0.1", port=8080, path="/sse"
        )

    @patch("cortex.main.get_effective_transport", return_value="streamable-http")
    @patch("cortex.main.mcp")
    def test_main_uses_streamable_http_transport_when_configured(
        self, mock_mcp: MagicMock, _mock_get_transport: MagicMock
    ) -> None:
        """Test that main() calls mcp.run with explicit host/port for streamable HTTP."""
        mock_mcp.run.side_effect = KeyboardInterrupt()
        with pytest.raises(SystemExit) as exc_info:
            main()
        assert exc_info.value.code == 0
        mock_mcp.run.assert_called_once_with(
            transport="streamable-http", host="127.0.0.1", port=8080
        )


class TestMCPStabilityConnectionErrorDetection:
    """Tests for is_connection_error() in mcp_stability_config."""

    def test_broken_resource_error_is_connection_error(self) -> None:
        """Test that anyio.BrokenResourceError is recognized as connection error."""
        # Arrange
        from cortex.core.mcp_stability_config import is_connection_error

        error = anyio.BrokenResourceError("Resource broken")

        # Act
        result = is_connection_error(error)

        # Assert
        assert result is True

    def test_closed_resource_error_is_connection_error(self) -> None:
        """Test that anyio.ClosedResourceError is recognized as connection error."""
        # Arrange
        from cortex.core.mcp_stability_config import is_connection_error

        error = anyio.ClosedResourceError()

        # Act
        result = is_connection_error(error)

        # Assert
        assert result is True

    def test_connection_error_is_connection_error(self) -> None:
        """Test that ConnectionError is recognized as connection error."""
        # Arrange
        from cortex.core.mcp_stability_config import is_connection_error

        error = ConnectionError("Connection failed")

        # Act
        result = is_connection_error(error)

        # Assert
        assert result is True

    def test_broken_pipe_error_is_connection_error(self) -> None:
        """Test that BrokenPipeError is recognized as connection error."""
        # Arrange
        from cortex.core.mcp_stability_config import is_connection_error

        error = BrokenPipeError("Broken pipe")

        # Act
        result = is_connection_error(error)

        # Assert
        assert result is True

    def test_oserror_with_connection_message_is_connection_error(self) -> None:
        """Test that OSError with connection-related message is recognized as connection error."""
        from cortex.core.mcp_stability_config import is_connection_error

        connection_errors = [
            OSError("Broken pipe"),
            OSError("Connection reset by peer"),
        ]

        for error in connection_errors:
            assert is_connection_error(error) is True

    def test_oserror_without_connection_message_is_not_connection_error(self) -> None:
        """Test that non-connection OSError is not treated as connection error."""
        from cortex.core.mcp_stability_config import is_connection_error

        error = OSError("Permission denied")
        assert is_connection_error(error) is False

    def test_runtime_error_with_connection_message_is_connection_error(self) -> None:
        """RuntimeError is connection error only when message indicates closure."""
        from cortex.core.mcp_stability_config import is_connection_error

        error = RuntimeError("MCP error -32000: Connection closed")
        assert is_connection_error(error) is True

        generic = RuntimeError("Runtime error")
        assert is_connection_error(generic) is False

        other_connection_messages = [
            "Connection closed",
            "connection reset",
            "broken pipe",
            "MCP ERROR -32000: CONNECTION CLOSED",
        ]
        for msg in other_connection_messages:
            assert is_connection_error(RuntimeError(msg)) is True, msg

    def test_value_error_is_not_connection_error(self) -> None:
        """Test that ValueError is not recognized as connection error."""
        # Arrange
        from cortex.core.mcp_stability_config import is_connection_error

        error = ValueError("Value error")

        # Act
        result = is_connection_error(error)

        # Assert
        assert result is False

    def test_resource_errors_are_not_connection_errors(self) -> None:
        """Ensure 'resource' errors are not misclassified as connection errors."""
        from cortex.core.mcp_stability_config import is_connection_error

        errors = [
            RuntimeError("resource not found"),
            RuntimeError("Resource limit exceeded"),
            RuntimeError("resource already exists"),
        ]

        for error in errors:
            assert is_connection_error(error) is False

    def test_tool_not_found_is_not_connection_error(self) -> None:
        """Ensure 'tool not found' is not treated as connection error."""
        from cortex.core.mcp_stability_config import is_connection_error

        error = RuntimeError("tool not found")
        assert is_connection_error(error) is False

    def test_cancelled_error_is_connection_error(self) -> None:
        """CancelledError is treated as connection-related for retry logic."""
        import asyncio

        from cortex.core.mcp_stability_config import is_connection_error

        error = asyncio.CancelledError()
        assert is_connection_error(error) is True

    def test_base_exception_group_connection_detection(self) -> None:
        """BaseExceptionGroup containing a connection error is detected."""
        from builtins import BaseExceptionGroup

        import anyio

        from cortex.core.mcp_stability_config import is_connection_error

        broken = anyio.BrokenResourceError("Resource broken")
        group = BaseExceptionGroup("group", [broken])
        assert is_connection_error(group) is True

    def test_base_exception_group_without_connection_error_is_not_connection_error(
        self,
    ) -> None:
        """BaseExceptionGroup with only non-connection errors is not a connection error."""
        from builtins import BaseExceptionGroup

        from cortex.core.mcp_stability_config import is_connection_error

        group = BaseExceptionGroup("group", [ValueError("some error")])
        assert is_connection_error(group) is False
