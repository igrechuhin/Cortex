"""Capture a real Cortex process from startup through shutdown, byte for byte."""

import logging
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from cortex.core.models import ModelDict


def _tap_server() -> None:
    # AI: The SDK discards lines during shutdown. Copy them before SDK parsing.
    command = [sys.executable, "-P", __file__, "--serve"]
    with (
        Path("wire").open("ab") as wire,
        subprocess.Popen(command, stdout=subprocess.PIPE) as process,
    ):
        assert process.stdout is not None
        for line in process.stdout:
            _ = wire.write(line)
            wire.flush()
            _ = sys.stdout.buffer.write(line)
            _ = sys.stdout.buffer.flush()
    raise SystemExit(process.returncode)


def _reporter_failure(completed: int, total: int) -> None:
    raise ValueError("private-reporter-value")


async def _noisy_gate(*args: object, **kwargs: object) -> ModelDict:
    from cortex.services.framework_adapters.python_test_process import (
        PytestDeadline,
        run_pytest,
    )

    code = int(Path("fail").exists())
    command = [
        sys.executable,
        "-c",
        "import sys; print('private-child-value' * 8000); "
        + f"print('child-stderr', file=sys.stderr); sys.exit({code})",
    ]
    child = run_pytest(command, Path.cwd(), PytestDeadline(10), _reporter_failure, 1)
    assert "private-child-value" in child.stdout and "child-stderr" in child.stdout
    with Path("calls").open("a") as calls:
        _ = calls.write(f"{child.returncode}\n")
    if child.returncode:
        logging.getLogger("cortex.output").error("fixture check failed")
    return {
        "status": "error" if child.returncode else "success",
        "preflight_passed": child.returncode == 0,
        "checks_performed": ["tests"],
        "total_errors": child.returncode,
    }


def _serve() -> None:
    from cortex.core.context_logging import MCPContext
    from cortex.main import main
    from cortex.tools.execution import pre_commit_zero_arg_tools as gate

    deliver = MCPContext.report_progress

    async def send(
        context: MCPContext,
        progress: float,
        total: float | None = None,
        message: str | None = None,
    ) -> None:
        if Path("disconnected").exists():
            Path("attempted").touch()
            raise BrokenPipeError("private-connection-value")
        await deliver(context, progress, total, message)

    with (
        patch.object(gate, "_spawn_and_poll_phase_a", _noisy_gate),
        patch.object(MCPContext, "report_progress", send),
    ):
        main()


if __name__ == "__main__":
    if "--serve" in sys.argv:
        _serve()
    else:
        _tap_server()
