"""Bound cancellation to a single pytest launch and verify descendant exit."""

import logging
import subprocess
import time
from collections.abc import Callable

from .darwin_process_lineage import DarwinProcessLineage

logger = logging.getLogger(__name__)
_TERMINATE_GRACE_SECONDS = 0.2


class PytestTimeout(subprocess.TimeoutExpired):
    """Keep execution failure separate from proof that retry is safe."""

    def __init__(self, cause: subprocess.TimeoutExpired, verified: bool) -> None:
        super().__init__(cause.cmd, cause.timeout, cause.output, cause.stderr)
        self.verified = verified


def bind_pytest_verifier(process: subprocess.Popen[bytes]) -> Callable[[float], bool]:
    """Capture identity while the unreaped child still reserves its PID."""
    lineage = DarwinProcessLineage.open()
    launcher_id = lineage.creation_id(process.pid) if lineage is not None else None

    def verify(deadline: float) -> bool:
        return (
            lineage is not None
            and launcher_id is not None
            and time.monotonic() < deadline
            and lineage.verify_after_reap(launcher_id, deadline)
        )

    return verify


def cancel_pytest(
    process: subprocess.Popen[bytes],
    deadline: float,
    verify: Callable[[float], bool] | None,
) -> bool:
    """Escalate only against our direct child. Never signal a shared group."""
    try:
        if process.poll() is None:
            process.terminate()
            remaining = max(0.0, deadline - time.monotonic())
            grace = min(_TERMINATE_GRACE_SECONDS, remaining)
            try:
                _ = process.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                process.kill()
                _ = process.wait(timeout=max(0.0, deadline - time.monotonic()))
    except (OSError, subprocess.TimeoutExpired):
        logger.warning("Pytest exit could not be confirmed", exc_info=True)
        return False
    # AI: A launcher can exit before its descendants and a child can leave
    # the worker group. Only positive lineage evidence permits a retry.
    return verify is not None and verify(deadline)
