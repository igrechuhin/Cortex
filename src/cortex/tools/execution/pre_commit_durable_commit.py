# cspell:words reflog REFLOG
"""Start and observe one detached, candidate-bound ordered commit."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import cast
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from cortex.core.execution_env import ExecutionEnvironment
from cortex.core.models import ModelDict
from cortex.tools.execution.pre_commit_documentation import (
    DOCUMENTATION_ONLY,
    DocumentationCommitVerdict,
    documentation_commit_paths,
)
from cortex.tools.execution.pre_commit_final_adapter import (
    staged_final_preparation_complete,
)
from cortex.tools.execution.pre_commit_final_ref_guard import commit_verified_tree
from cortex.tools.execution.pre_commit_final_tree import (
    FinalSwiftResult,
    StagedCandidate,
    capture_staged_candidate,
)
from cortex.tools.execution.pre_commit_ordered import OrderedGate, ordered_gate_scope
from cortex.tools.execution.pre_commit_ordered_receipt import (
    ORDERED_COMMIT_RECEIPT_VERSION,
    CommitInputs,
    OrderedCommitReceipt,
    committed_revision,
    hash_message,
    observe_commit_inputs,
    read_receipt,
    write_receipt,
)
from cortex.tools.execution.pre_commit_process import (
    build_worker_cmd,
    is_process_alive,
    pre_commit_worker_log_path,
    read_result_file,
    spawn_detached_process,
)
from cortex.tools.execution.pre_commit_worker_verdict import (
    parse_ordered_worker_verdict,
)
from cortex.tools.execution.pre_commit_workspace import (
    WorkspaceBusy,
    busy_response,
    workspace_lease,
)
from cortex.tools.execution.session_paths import session_dir
from cortex.tools.execution.swift_commit_tests import SwiftSelectionVerdict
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
    timeout: int = Field(default=900, gt=0)
    coverage_threshold: float = Field(default=0.90, ge=0, le=1)
    run_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{12}$")
    recovery: bool = False

    def check_candidate(self, root: Path) -> None:
        if time.time() >= self.deadline:
            raise ValueError("The ordered commit attempt expired")
        if capture_staged_candidate(root) != self.candidate:
            raise ValueError("The prepared commit candidate changed")

    def observe_inputs(self, *, include_products: bool) -> CommitInputs | None:
        """Measure this request's effective verifier settings and local inputs."""
        return observe_commit_inputs(
            Path(self.candidate.root),
            self.timeout,
            self.coverage_threshold,
            self.run_id,
            include_products=include_products,
        )

    def commit(self, root: Path, receipt: OrderedCommitReceipt | None = None) -> str:
        """Write the verified candidate through the guarded Git transaction."""
        self.check_candidate(root)
        candidate = self.candidate
        if candidate.branch is None or candidate.tree is None:
            raise ValueError("An exact tree and local branch are required")
        previous = os.environ.get("GIT_REFLOG_ACTION")
        if receipt is not None:
            os.environ["GIT_REFLOG_ACTION"] = receipt.reflog_action
        try:
            return commit_verified_tree(
                root,
                candidate.branch,
                candidate.head,
                candidate.tree,
                self.message,
                index_hash=candidate.index_hash,
                deadline=self.deadline,
            )
        finally:
            if previous is None:
                _ = os.environ.pop("GIT_REFLOG_ACTION", None)
            else:
                os.environ["GIT_REFLOG_ACTION"] = previous


class OrderedCommitFinalizationError(RuntimeError):
    """A Git or publication failure after the ordered pass went green."""

    def __init__(self, cause: Exception, recovery: bool) -> None:
        super().__init__(str(cause))
        self.retry_allowed = not recovery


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
    result_path: Path,
    checks: dict[str, object],
    markdown: dict[str, object] | None,
    initial_inputs: CommitInputs | None,
) -> dict[str, object]:
    """Accept only a complete green pass and record what it checked before Git."""
    if checks.get("success") is not True:
        return checks
    paths = (
        documentation_commit_paths(root, request.candidate)
        if checks.get("commit_scope") == DOCUMENTATION_ONLY
        else ()
    )
    verdict = parse_ordered_worker_verdict(
        {"result": checks, "markdown_result": markdown},
        request.coverage_threshold,
        documentation_paths=paths,
    )
    if not verdict.passed():
        raise ValueError("The ordered commit checks did not pass")
    request.check_candidate(root)
    inputs = request.observe_inputs(include_products=True) if initial_inputs else None
    if initial_inputs is not None and inputs is not None:
        if inputs.sources != initial_inputs.sources:
            inputs = None
    receipt = _verified_receipt(request, verdict, inputs)
    return finalize_ordered_commit(root, request, result_path, receipt, verdict=verdict)


def _verified_receipt(
    request: OrderedCommitRequest,
    verdict: FinalSwiftResult | SwiftSelectionVerdict | DocumentationCommitVerdict,
    inputs: CommitInputs | None,
) -> OrderedCommitReceipt | None:
    if request.run_id is None:
        return None
    return OrderedCommitReceipt(
        version=ORDERED_COMMIT_RECEIPT_VERSION,
        run_id=request.run_id,
        candidate=request.candidate,
        message_hash=hash_message(request.message),
        verified_at=time.time(),
        inputs=inputs,
        verdict=verdict,
        transaction=uuid4().hex,
    )


def reusable_ordered_receipt(
    result_path: Path, request: OrderedCommitRequest, inputs: CommitInputs | None
) -> OrderedCommitReceipt | None:
    """Read a receipt only during a recovery of the same authorized request."""
    if not request.recovery or request.run_id is None:
        return None
    receipt = read_receipt(result_path)
    if (
        receipt is not None
        and receipt.matches(request.run_id, request.message, request.candidate.tree)
        and receipt.permits_retry(request.candidate, inputs)
    ):
        verdict = receipt.verdict
        if isinstance(verdict, DocumentationCommitVerdict) and (
            documentation_commit_paths(Path(request.candidate.root), request.candidate)
            != verdict.documentation_paths
        ):
            return None
        return receipt
    return None


def finalize_ordered_commit(
    root: Path,
    request: OrderedCommitRequest,
    result_path: Path,
    receipt: OrderedCommitReceipt | None,
    *,
    reused: bool = False,
    verdict: (
        FinalSwiftResult | SwiftSelectionVerdict | DocumentationCommitVerdict | None
    ) = None,
) -> dict[str, object]:
    """Keep Git's ordinary hook and exact reference-transaction guards on retry."""
    if receipt is not None and not reused:
        try:
            write_receipt(result_path, receipt)
        except OSError:
            logger.warning("Could not retain ordered commit verification evidence")
    try:
        sha = request.commit(root, receipt)
        if receipt is not None:
            write_receipt(
                result_path,
                receipt.model_copy(
                    update={"commit_sha": sha, "reused_verification": reused}
                ),
            )
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise OrderedCommitFinalizationError(exc, request.recovery) from exc
    checked = receipt.verdict if receipt is not None else verdict
    return committed_result(request.candidate, sha, reused=reused, verdict=checked)


def committed_result(
    candidate: StagedCandidate,
    sha: str,
    *,
    reused: bool = False,
    verdict: (
        FinalSwiftResult | SwiftSelectionVerdict | DocumentationCommitVerdict | None
    ) = None,
) -> dict[str, object]:
    """Report verified Git success with the original candidate tree."""
    selection = verdict if isinstance(verdict, SwiftSelectionVerdict) else None
    documentation = (
        verdict.report() if isinstance(verdict, DocumentationCommitVerdict) else {}
    )
    return {
        "status": "success",
        "commit_sha": sha,
        "committed_tree": candidate.tree,
        "full_suite_validated": selection is None,
        **documentation,
        "reused_ordered_verification": reused,
        **(
            {
                "test_scope": "selected_tests",
                "coverage_scope": "changed_production_lines",
                "swift_selection_verdict": selection.model_dump(mode="json"),
            }
            if selection is not None
            else {}
        ),
    }


def _error(message: str) -> ModelDict:
    return {"status": "error", "preflight_passed": False, "error": message}


def _launch(
    job: _OrderedCommitJob,
    env: ExecutionEnvironment,
    previous: dict[str, object] | None,
) -> None:
    from cortex.tools.execution.pre_commit_worker import atomic_write

    with workspace_lease(job.root, job.job_id):
        if not _same_result(job.path, previous):
            return
        candidate = capture_staged_candidate(job.root)
        if candidate.tree != job.tree or candidate.branch is None:
            raise ValueError("The staged candidate differs from the prepared tree")
        cmd = job.command(candidate, recovery=previous is not None or job.path.exists())
        # Reserve an attempt before starting the process. A missing PID after
        # an uncertain launch must fail closed instead of starting another suite.
        atomic_write(
            job.path,
            {"version": 1, "status": "reserved", "deadline": time.time() + 30},
        )
        log_path = pre_commit_worker_log_path(job.path.parent, job.job_id)
        with ordered_gate_scope(OrderedGate.COMMIT):
            _ = spawn_detached_process(cmd, log_path, job.root, env)


def _same_result(path: Path, previous: dict[str, object] | None) -> bool:
    """A parallel poll may have already reserved the single recovery attempt."""
    try:
        return json.loads(path.read_bytes()) == previous
    except FileNotFoundError:
        return previous is None
    except ValueError:
        return previous is None


class _OrderedCommitJob(BaseModel):
    """The authorization and execution settings held by the MCP caller."""

    root: Path
    run_id: str
    tree: str
    message: str
    timeout: int
    coverage: float

    @property
    def job_id(self) -> str:
        identity = f"ordered-commit:{self.run_id}:{self.tree}".encode()
        return hashlib.sha256(identity).hexdigest()[:12]

    @property
    def path(self) -> Path:
        return ordered_commit_result_path(session_dir(self.root), self.job_id)

    def command(self, candidate: StagedCandidate, *, recovery: bool) -> list[str]:
        request = OrderedCommitRequest(
            candidate=candidate,
            message=self.message,
            # AI: Allow the suite timeout, plus Git hooks and preceding checks.
            deadline=time.time() + self.timeout + 1800,
            timeout=self.timeout,
            coverage_threshold=self.coverage,
            run_id=self.run_id,
            recovery=recovery or read_receipt(self.path) is not None,
        )
        cmd = build_worker_cmd(
            self.root, self.path, [], self.timeout, self.coverage, True, True
        )
        return [
            *cmd,
            "--ordered-gate",
            OrderedGate.COMMIT,
            f"--authorized-commit={request.model_dump_json()}",
        ]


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
    job = _OrderedCommitJob(
        root=root,
        run_id=get_session_id(root, mint=False, pipeline="commit"),
        tree=tree,
        message=message,
        timeout=timeout,
        coverage=coverage,
    )
    try:
        if not staged_final_preparation_complete(root, job.run_id, standard=True):
            return _error("Checkpoint, documentation and staging must complete")
        if requested_job is not None and requested_job != job.job_id:
            return _error(
                "The requested ordered commit job does not match this attempt"
            )
        return await _resume_or_launch(job, env)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return _error(str(exc))


async def _resume_or_launch(
    job: _OrderedCommitJob, env: ExecutionEnvironment
) -> ModelDict:
    previous, status = await read_result_file(job.path)
    if _can_recover_report(previous, status) and (report := _recover_report(job)):
        return report
    if previous is None or _retryable_failure(previous, status):
        try:
            _launch(job, env, previous)
        except WorkspaceBusy:
            return cast(ModelDict, busy_response())
    return await _read_commit_status(job.path, job.job_id)


def _retryable_failure(payload: dict[str, object] | None, status: str | None) -> bool:
    return (
        status == "error"
        and payload is not None
        and payload.get("retry_finalization") is True
    )


def _can_recover_report(payload: dict[str, object] | None, status: str | None) -> bool:
    if status == "running" and payload is not None:
        pid = payload.get("pid")
        return isinstance(pid, int) and not is_process_alive(pid)
    return status not in ("running", "reserved", "completed")


def _recover_report(job: _OrderedCommitJob) -> ModelDict | None:
    receipt = read_receipt(job.path)
    if receipt is None or not receipt.matches(job.run_id, job.message, job.tree):
        return None
    sha = committed_revision(job.root, receipt)
    if sha is None:
        if receipt.commit_sha is not None:
            return _error(
                "Git reported a completed commit whose object cannot be verified"
            )
        return None
    report = committed_result(
        receipt.candidate,
        sha,
        reused=receipt.reused_verification,
        verdict=receipt.verdict,
    )
    return {
        **cast(ModelDict, report),
        "recovered_commit_report": True,
        "job_id": job.job_id,
    }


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
