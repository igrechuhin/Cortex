"""Start and observe one detached, candidate-bound ordered commit."""

from __future__ import annotations

import hashlib
import logging
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import cast

from pydantic import BaseModel, ConfigDict, Field

from cortex.core.execution_env import ExecutionEnvironment
from cortex.core.models import ModelDict
from cortex.tools.execution.pre_commit_final_adapter import (
    parse_worker_verdict,
    staged_final_preparation_complete,
)
from cortex.tools.execution.pre_commit_final_ref_guard import commit_verified_tree
from cortex.tools.execution.pre_commit_final_tree import (
    StagedCandidate,
    capture_staged_candidate,
)
from cortex.tools.execution.pre_commit_ordered import OrderedGate, ordered_gate_scope
from cortex.tools.execution.pre_commit_process import (
    build_worker_cmd,
    is_process_alive,
    pre_commit_worker_log_path,
    read_result_file,
    spawn_detached_process,
)
from cortex.tools.execution.pre_commit_workspace import (
    WorkspaceBusy,
    busy_response,
    workspace_lease,
)
from cortex.tools.execution.session_paths import session_dir
from cortex.tools.session.pipeline_handoff_session import get_session_id

logger = logging.getLogger(__name__)

DURABLE_COMMIT_INTENT = "run-ordered-commit"


def ordered_commit_result_path(directory: Path, job_id: str) -> Path:
    """Keep commit outcomes independent of disposable gate caches."""
    return directory / f"ordered_commit_{job_id}.json"


class OrderedCommitRequest(BaseModel):
    """Native launch parameters for the worker's single verification attempt."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    candidate: StagedCandidate
    message: str = Field(min_length=1)
    deadline: float = Field(allow_inf_nan=False)

    def check_candidate(self, root: Path) -> None:
        if time.time() >= self.deadline:
            raise ValueError("The ordered commit attempt expired")
        if capture_staged_candidate(root) != self.candidate:
            raise ValueError("The prepared commit candidate changed")

    def commit(self, root: Path) -> str:
        """Write the verified candidate through the guarded Git transaction."""
        self.check_candidate(root)
        candidate = self.candidate
        if candidate.branch is None or candidate.tree is None:
            raise ValueError("An exact tree and local branch are required")
        return commit_verified_tree(
            root,
            candidate.branch,
            candidate.head,
            candidate.tree,
            self.message,
            index_hash=candidate.index_hash,
            deadline=self.deadline,
        )


def commit_progress(
    result_path: Path, started: float, pid: int, quality_gate: bool
) -> Callable[[str], None]:
    """Report the current check without interrupting the commit on write failure."""
    from cortex.tools.execution.pre_commit_worker import write_status

    def report_check(name: str) -> None:
        try:
            write_status(
                result_path,
                "running",
                pid,
                quality_gate,
                started_at=started,
                current_check=name,
            )
        except OSError:
            logger.warning("Could not report the active commit check: %s", name)

    return report_check


def complete_ordered_commit(
    root: Path,
    request: OrderedCommitRequest,
    checks: dict[str, object],
    markdown: dict[str, object] | None,
    coverage: float,
) -> dict[str, object]:
    """Accept only checks just executed in this worker and commit exact inputs."""
    if checks.get("success") is not True:
        return checks
    with ordered_gate_scope(OrderedGate.COMMIT):
        verdict = parse_worker_verdict(
            {"result": checks, "markdown_result": markdown}, coverage, standard=True
        )
    if not verdict.passed():
        raise ValueError("The ordered commit checks did not pass")
    sha = request.commit(root)
    return {
        "status": "success",
        "commit_sha": sha,
        "committed_tree": request.candidate.tree,
        "full_suite_validated": True,
    }


def _error(message: str) -> ModelDict:
    return {"status": "error", "preflight_passed": False, "error": message}


def _launch(
    root: Path,
    result_path: Path,
    job_id: str,
    tree: str,
    message: str,
    timeout: int,
    coverage: float,
    env: ExecutionEnvironment,
) -> None:
    from cortex.tools.execution.pre_commit_worker import atomic_write

    with workspace_lease(root, job_id):
        if result_path.exists():
            return
        candidate = capture_staged_candidate(root)
        if candidate.tree != tree or candidate.branch is None:
            raise ValueError("The staged candidate differs from the prepared tree")
        # The budget includes the configured suite timeout plus the normal Git
        # hook budget and time for the preceding ordered checks.
        request = OrderedCommitRequest(
            candidate=candidate, message=message, deadline=time.time() + timeout + 1800
        )
        cmd = build_worker_cmd(root, result_path, [], timeout, coverage, True, True)
        cmd.extend(("--ordered-gate", OrderedGate.COMMIT))
        cmd.append(f"--authorized-commit={request.model_dump_json()}")
        # Reserve an attempt before starting the process. A missing PID after
        # an uncertain launch must fail closed instead of starting another suite.
        atomic_write(
            result_path,
            {"version": 1, "status": "reserved", "deadline": time.time() + 30},
        )
        log_path = pre_commit_worker_log_path(session_dir(root), job_id)
        with ordered_gate_scope(OrderedGate.COMMIT):
            _ = spawn_detached_process(cmd, log_path, root, env)


def _job_identity(root: Path, tree: str) -> tuple[str, str, Path]:
    run_id = get_session_id(root, mint=False, pipeline="commit")
    identity = f"ordered-commit:{run_id}:{tree}".encode()
    job_id = hashlib.sha256(identity).hexdigest()[:12]
    return run_id, job_id, ordered_commit_result_path(session_dir(root), job_id)


async def run_durable_commit(
    root: Path,
    tree: object,
    message: object,
    timeout: int,
    coverage: float,
    env: ExecutionEnvironment,
    requested_job: object = None,
) -> ModelDict:
    """Maintain at most one job per prepared commit run and tree."""
    if not isinstance(tree, str) or not isinstance(message, str) or not message.strip():
        return _error("The prepared tree and authorized commit message are required")
    run_id, job_id, result_path = _job_identity(root, tree)
    try:
        if not staged_final_preparation_complete(root, run_id, standard=True):
            return _error("Checkpoint, documentation and staging must complete")
        if requested_job is not None and (
            requested_job != job_id or not result_path.exists()
        ):
            return _error(
                "The requested ordered commit job does not match this attempt"
            )
        if not result_path.exists():
            _launch(root, result_path, job_id, tree, message, timeout, coverage, env)
        return await _read_commit_status(result_path, job_id)
    except WorkspaceBusy:
        if result_path.exists():
            return await _read_commit_status(result_path, job_id)
        return cast(ModelDict, busy_response())
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return _error(str(exc))


async def _read_commit_status(result_path: Path, job_id: str) -> ModelDict:
    payload, status = await read_result_file(result_path)
    if status == "completed" and payload is not None:
        result = payload.get("result")
        if isinstance(result, dict):
            return {**cast(ModelDict, result), "job_id": job_id}
    if status == "error" and payload is not None:
        return _error(str(payload.get("error", "Ordered commit worker failed")))
    if status == "running" and payload is not None:
        pid = payload.get("pid")
        if isinstance(pid, int) and not is_process_alive(pid):
            return _error("Ordered commit worker exited without a result")
    if status == "reserved" and payload is not None:
        deadline = payload.get("deadline")
        if not isinstance(deadline, (float, int)) or time.time() >= deadline:
            return _error("The reserved ordered commit attempt expired")
    if status in ("reserved", "running"):
        response: ModelDict = {
            "status": "running",
            "preflight_passed": True,
            "job_id": job_id,
        }
        if payload is not None and isinstance(
            current_check := payload.get("current_check"), str
        ):
            response["current_check"] = current_check
        return response
    return _error("No valid result for the ordered commit attempt")
