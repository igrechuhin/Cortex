"""Deadline-aware pytest output collection and progress reporting."""

import logging
import os
import selectors
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .base import ProgressCallback
from .python_adapter_parsing import is_pytest_result_line, should_report_progress
from .python_test_cleanup import PytestTimeout, bind_pytest_verifier, cancel_pytest

logger = logging.getLogger(__name__)
_PROGRESS_HEARTBEAT_SECONDS = 20
_CALLBACK_GRACE_SECONDS = 0.1
_CLEANUP_SECONDS = 1.0
_READ_BYTES = 65536
_DIAGNOSTIC_BYTES = 8192


class PytestDeadline:
    """One monotonic budget across discovery, launch, output and exit."""

    def __init__(
        self, timeout: int | None, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._clock = clock
        self._timeout = timeout
        self._end = None if timeout is None else clock() + timeout

    def limited(self, seconds: int) -> "PytestDeadline":
        """Discovery retains its own cap without extending the test deadline."""
        probe = PytestDeadline(seconds, self._clock)
        if self._end is not None and probe._end is not None:
            probe._end = min(self._end, probe._end)
        return probe

    def remaining(self, command: list[str]) -> float | None:
        if self._end is None:
            return None
        remaining = self._end - self._clock()
        if remaining <= 0:
            raise subprocess.TimeoutExpired(command, self._timeout or 0)
        return remaining


class _PytestProgress:
    """Coalesce progress while a callback is busy. Never give it the pipe."""

    def __init__(self, callback: ProgressCallback, total: int) -> None:
        self._callback = callback
        self._total = total
        self._completed = 0
        self._pending = b""
        self._changed = threading.Event()
        self._closed = False
        self._cancelled = False
        self._thread = threading.Thread(
            target=self._callback_loop, name="pytest-progress", daemon=True
        )
        self._thread.start()

    def _callback_loop(self) -> None:
        delivered = -1
        while True:
            self._changed.clear()
            closed = self._closed
            completed = self._completed
            if self._cancelled or (closed and completed == delivered):
                return
            try:
                self._callback(completed, self._total)
            except Exception:
                logger.warning("Test progress delivery failed")
                return
            delivered = completed
            if closed:
                return
            _ = self._changed.wait(_PROGRESS_HEARTBEAT_SECONDS)

    def observe(self, chunk: bytes) -> None:
        # AI: Limit only the progress parser's incomplete line. A long line
        # must not cause quadratic work or truncate the actual test log.
        lines = (self._pending + chunk).split(b"\n")
        self._pending = lines.pop()[-_DIAGNOSTIC_BYTES:]
        for line in lines:
            if self._completed >= self._total:
                break
            if is_pytest_result_line(line.decode(errors="replace")):
                self._completed += 1
                if should_report_progress(self._completed, self._total):
                    self._changed.set()

    def finish(
        self, success: bool, deadline: float, *, cancelled: bool = False
    ) -> None:
        self._cancelled = cancelled
        if success:
            self._completed = self._total
        self._closed = True
        self._changed.set()
        budget = max(0.0, deadline - time.monotonic())
        self._thread.join(timeout=min(budget, _CALLBACK_GRACE_SECONDS))


def _collect_pytest_output(
    process: subprocess.Popen[bytes],
    command: list[str],
    deadline: PytestDeadline,
    progress: _PytestProgress | None,
    output: bytearray,
) -> int:
    assert process.stdout is not None
    with selectors.DefaultSelector() as selector:
        fd = process.stdout.fileno()
        _ = selector.register(fd, selectors.EVENT_READ)
        while True:
            if not selector.select(deadline.remaining(command)):
                continue
            # AI: Read one ready chunk per budget check. Buffered readline can
            # block on a partial line even after the descriptor became ready.
            chunk = os.read(fd, _READ_BYTES)
            if not chunk:
                break
            output.extend(chunk)
            if progress is not None:
                progress.observe(chunk)
    code = process.wait(timeout=deadline.remaining(command))
    _ = deadline.remaining(command)
    return code


def _abort_pytest(
    process: subprocess.Popen[bytes],
    progress: _PytestProgress | None,
    output: bytearray,
    exc: BaseException,
    verify: Callable[[float], bool] | None,
) -> None:
    cleanup = time.monotonic() + _CLEANUP_SECONDS
    if progress is not None:
        progress.finish(False, cleanup, cancelled=True)
    verified = cancel_pytest(process, cleanup, verify)
    if isinstance(exc, subprocess.TimeoutExpired):
        exc.output = bytes(output[-_DIAGNOSTIC_BYTES:])
        raise PytestTimeout(exc, verified) from exc
    if isinstance(exc, Exception):
        raise subprocess.SubprocessError(f"Pytest interrupted: {exc}") from exc


def _launch_owned_pytest(
    command: list[str], root: Path, deadline: PytestDeadline
) -> subprocess.Popen[bytes]:
    try:
        _ = deadline.remaining(command)
    except subprocess.TimeoutExpired as exc:
        raise PytestTimeout(exc, verified=True) from exc
    return subprocess.Popen(
        command, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
    )


def run_pytest(
    command: list[str],
    root: Path,
    deadline: PytestDeadline,
    callback: ProgressCallback | None = None,
    total: int = 0,
) -> subprocess.CompletedProcess[str]:
    """Drain pytest without a blocking reader or an implicit unbounded wait."""
    process = _launch_owned_pytest(command, root, deadline)
    verify: Callable[[float], bool] | None = None
    progress = None
    output = bytearray()
    assert process.stdout is not None
    with process.stdout:
        try:
            verify = bind_pytest_verifier(process)
            if callback is not None:
                progress = _PytestProgress(callback, total)
            code = _collect_pytest_output(process, command, deadline, progress, output)
        except BaseException as exc:
            _abort_pytest(process, progress, output, exc, verify)
            raise
    if progress is not None:
        progress.finish(code == 0, time.monotonic() + _CALLBACK_GRACE_SECONDS)
    return subprocess.CompletedProcess(
        command, code, output.decode(errors="replace"), ""
    )
