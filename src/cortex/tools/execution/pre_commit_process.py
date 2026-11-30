"""Subprocess lifecycle and async polling for detached pre-commit workers.

Spawns the worker module as a detached process and polls the result JSON file.
State machine and job orchestration live in ``pre_commit_detached``.
"""

# cspell:words addopts

from __future__ import annotations

import asyncio
import json
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import cast

from cortex.core.context_logging import LogLevel, MCPContext, log_client
from cortex.core.execution_env import ExecutionEnvironment
from cortex.core.models import OperationStatus
from cortex.tools.execution.pre_commit_ownership import current_owner
from cortex.tools.execution.pre_commit_workspace import inherited_lease, workspace_lease
from cortex.tools.execution.session_paths import session_dir

logger = logging.getLogger(__name__)

_HEARTBEAT_MAX_DOTS = 500

# AI: Fast runs finish in <30s; 1s polling reduces idle wait vs 2s fixed interval.
_POLL_FAST_SECONDS = 1.0
_POLL_SLOW_SECONDS = 3.0
_POLL_FAST_WINDOW_SECONDS = 30.0
_WORKERS: list[subprocess.Popen[bytes]] = []


def reap_detached_workers() -> None:
    """Poll retained children so terminal process groups do not stay zombies."""
    _WORKERS[:] = [worker for worker in _WORKERS if worker.poll() is None]


def _watch_detached_worker(process: subprocess.Popen[bytes]) -> None:
    """Reap our child even if the owning MCP server gets no more requests."""
    # Popen serializes wait() and poll() for this specific child. A daemon
    # thread does not stop the detached worker from surviving server shutdown.
    watcher = threading.Thread(
        target=process.wait, name="cortex-quality-worker-reaper", daemon=True
    )
    try:
        watcher.start()
    except RuntimeError:
        # The existing request-bound polling still holds the process handle.
        logger.warning("Could not start detached worker reaper", exc_info=True)


def poll_interval_for_elapsed(elapsed_seconds: float) -> float:
    """Return sleep duration before next poll (adaptive backoff after 30s)."""
    if elapsed_seconds < _POLL_FAST_WINDOW_SECONDS:
        return _POLL_FAST_SECONDS
    return _POLL_SLOW_SECONDS


def pre_commit_result_path(sd: Path, args_hash: str) -> Path:
    """Path to the JSON result file for a given args hash."""
    return sd / f"pre_commit_result_{args_hash}.json"


def pre_commit_worker_log_path(sd: Path, args_hash: str) -> Path:
    """Path to the worker stdout/stderr log for a given args hash."""
    return sd / f"pre_commit_worker_{args_hash}.log"


def is_process_alive(pid: int) -> bool:
    """Return True if a process with the given PID is still running."""
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def build_worker_cmd(
    project_root: Path,
    rp: Path,
    checks: list[str],
    timeout: int,
    coverage_threshold: float,
    strict_mode: bool,
    include_markdown_lint: bool,
    test_filter: str | None = None,
) -> list[str]:
    """Build argv for the detached worker subprocess."""
    cmd = [
        sys.executable,
        "-m",
        "cortex.tools.execution.pre_commit_worker",
        "--result-file",
        str(rp),
        "--project-root",
        str(project_root),
        "--timeout",
        str(timeout),
        "--coverage-threshold",
        str(coverage_threshold),
    ]
    cmd.extend(_worker_check_arguments(checks, strict_mode, include_markdown_lint))
    if test_filter is not None:
        cmd.append(f"--test-filter={test_filter}")
    return cmd


def _worker_check_arguments(
    checks: list[str], strict_mode: bool, include_markdown_lint: bool
) -> list[str]:
    """Build check-selection flags independently of worker paths and budgets."""
    arguments = ["--checks", *checks] if checks else []
    if strict_mode:
        arguments.append("--strict")
    if include_markdown_lint:
        arguments.append("--include-markdown-lint")
    return arguments


def build_fix_worker_cmd(
    project_root: Path,
    rp: Path,
    include_markdown_fix: bool,
) -> list[str]:
    """Build argv for the detached fix worker subprocess."""
    cmd = [
        sys.executable,
        "-m",
        "cortex.tools.execution.pre_commit_fix_worker",
        "--result-file",
        str(rp),
        "--project-root",
        str(project_root),
    ]
    if include_markdown_fix:
        cmd.append("--include-markdown-fix")
    return cmd


def _build_worker_env(project_root: Path) -> dict[str, str]:
    """Build env for detached workers with project source precedence."""
    from cortex.tools.execution.pre_commit_ordered import OrderedGate, ordered_gate

    env = os.environ.copy()
    if ordered_gate.get() in (OrderedGate.COMMIT, OrderedGate.FULL, OrderedGate.ALL):
        # AI: Ambient pytest options can narrow collection without a Cortex test filter.
        _ = env.pop("PYTEST_ADDOPTS", None)
    src_root = project_root / "src"
    if src_root.is_dir():
        env["PYTHONPATH"] = (
            str(src_root.resolve()) + os.pathsep + env.get("PYTHONPATH", "")
        )
    return env


def spawn_detached_process(
    cmd: list[str],
    log_file: Path,
    project_root: Path,
    env: ExecutionEnvironment,
) -> int:
    """Start detached subprocess writing stdout/stderr and return its pid."""
    from cortex.tools.execution.pre_commit_final_worker_proof import (
        worker_challenge_env,
    )

    _ = env  # Reserved for non-local dispatch adapters.
    reap_detached_workers()
    request_id = log_file.stem.rsplit("_", 1)[-1]
    with workspace_lease(project_root, request_id), open(log_file, "w") as lf:
        # On Unix the child process inherits the fd after the parent's
        # `with` block closes its own handle; this is intentional so
        # stdout/stderr are captured in the detached log file.
        process_env = _build_worker_env(project_root)
        descriptors, lease_env = inherited_lease(project_root)
        process_env.update(lease_env)
        process_env.update(worker_challenge_env())
        process = subprocess.Popen(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=lf,
            stderr=lf,
            cwd=str(project_root),
            env=process_env,
            start_new_session=True,
            pass_fds=descriptors,
        )
        _WORKERS.append(process)
        _watch_detached_worker(process)
    return process.pid


def spawn_detached_worker(
    project_root: Path,
    checks: list[str],
    timeout: int,
    coverage_threshold: float,
    strict_mode: bool,
    include_markdown_lint: bool,
    args_hash: str,
    env: ExecutionEnvironment,
    quality_gate: bool = False,
    test_filter: str | None = None,
) -> Path:
    """Spawn a detached worker subprocess. Returns result file path."""
    sd = session_dir(project_root)
    rp = pre_commit_result_path(sd, args_hash)
    log_file = pre_commit_worker_log_path(sd, args_hash)
    cmd = build_worker_cmd(
        project_root,
        rp,
        checks,
        timeout,
        coverage_threshold,
        strict_mode,
        include_markdown_lint,
        test_filter,
    )
    if quality_gate:
        _append_quality_gate_args(cmd)
    pid = spawn_detached_process(cmd, log_file, project_root, env=env)
    publish_started_worker(rp, pid, quality_gate)
    logger.info("Spawned detached worker: hash=%s result=%s", args_hash, rp)
    return rp


def publish_started_worker(result_path: Path, pid: int, quality_gate: bool) -> None:
    """Expose the PID immediately without overwriting a worker-owned envelope."""
    try:
        with result_path.open("x") as result_file:
            json.dump(
                {
                    "version": 1,
                    "status": "running",
                    "pid": pid,
                    "owner": current_owner(),
                    "quality_gate_pending": quality_gate,
                },
                result_file,
            )
    except FileExistsError:
        pass  # The worker has already published its own status.


def _malformed_result_envelope(message: str) -> dict[str, object]:
    """Return a poll envelope so callers stop waiting (non-object JSON in result file)."""
    return {
        "version": 1,
        "status": OperationStatus.ERROR.value,
        "error": message,
    }


async def read_result_file(
    result_path: Path,
) -> tuple[dict[str, object] | None, str | None]:
    """Read result JSON if present. Returns (data, status) or (None, None)."""
    if not result_path.exists():
        return None, None
    try:
        # Avoid blocking the async event loop: file I/O runs on a worker thread.
        text = await asyncio.to_thread(result_path.read_text)
        parsed: object = json.loads(text)
    except (json.JSONDecodeError, OSError):
        return None, None
    # AI: json.loads can return str/list/primitive; .get would raise AttributeError and
    # break run_quality_gate / run_composite_workflow during poll (seen in production).
    if not isinstance(parsed, dict):
        bad = _malformed_result_envelope(
            f"Detached worker result file must contain a JSON object; got {type(parsed).__name__}"
        )
        return bad, OperationStatus.ERROR.value
    data = cast(dict[str, object], parsed)
    raw_status = data.get("status")
    status_str: str | None = raw_status if isinstance(raw_status, str) else None
    return data, status_str


def worker_died_error(pid: int) -> dict[str, object]:
    """Build error dict when worker process died."""
    return {
        "version": 1,
        "status": OperationStatus.ERROR.value,
        "error": f"Worker process {pid} died without writing result",
    }


def timeout_error(timeout: float) -> dict[str, object]:
    """Build error dict for poll timeout."""
    return {
        "version": 1,
        "status": "timeout",
        "error": f"Timeout waiting for worker result after {timeout}s",
    }


async def poll_for_result(
    result_path: Path,
    ctx: MCPContext | None,
    timeout: float = 900.0,
) -> dict[str, object]:
    """Poll for result file completion, sending heartbeat progress as dots.

    Each poll appends one dot to the message (capped at _HEARTBEAT_MAX_DOTS).
    Numeric fields are fixed at 0/0 so only the dot string is visible.
    """
    poll_start = time.time()
    deadline = poll_start + timeout
    dot_count = 0
    while time.time() < deadline:
        elapsed = time.time() - poll_start
        await asyncio.sleep(poll_interval_for_elapsed(elapsed))
        dot_count = min(dot_count + 1, _HEARTBEAT_MAX_DOTS)
        if ctx is not None:
            await log_client(ctx, LogLevel.DEBUG, "." * dot_count)
        data, status = await read_result_file(result_path)
        if data is None:
            continue
        if status == "completed" or status == "error":
            return data
        if status == "running":
            pid = data.get("pid")
            if isinstance(pid, int) and not is_process_alive(pid):
                return worker_died_error(pid)
    return timeout_error(timeout)


def _append_quality_gate_args(cmd: list[str]) -> None:
    from cortex.tools.execution.pre_commit_ordered import ordered_gate
    from cortex.tools.execution.pre_commit_test_reuse import gate_intent_json

    cmd.append("--quality-gate")
    if (mode := ordered_gate.get()) is not None:
        cmd.extend(("--ordered-gate", mode))
    if (intent := gate_intent_json()) is not None:
        cmd.extend(("--gate-test-intent", intent))
