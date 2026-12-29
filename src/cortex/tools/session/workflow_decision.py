"""Workflow decision commands share publication exclusion and the experience store."""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import cast

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.phase_outcomes import PhaseStatus
from cortex.experience.decision_evidence import DecisionRequest, DecisionSubject
from cortex.experience.decision_store import decision_transaction, save_decision
from cortex.experience.decisions import op_decision
from cortex.experience.recorder import experience_db_path, experience_session_id
from cortex.experience.store_core import ExperienceStoreCore
from cortex.experience.workflow_decision_handlers import (
    GateCommand,
    active_gate,
    handle_wait,
)
from cortex.experience.workflow_history import (
    WorkflowRun,
    read_run,
    stored_run,
    write_run,
)
from cortex.experience.workflow_identity import digest
from cortex.experience.workflow_recovery import (
    RECOVERY_ERRORS,
    check_lineage,
    verify_run,
)
from cortex.experience.workflow_wait import (
    GateRoute,
    GateTarget,
    WaitAction,
    WaitRequest,
    WorkflowGate,
)
from cortex.tools.execution.pre_commit_workspace import WorkspaceBusy, idle_workspace

from .phase_contracts import RESULT_MODELS
from .pipeline_handoff_lock import PipelineClaimLockTimeout, pipeline_claim_lock
from .pipeline_handoff_session import bind_suspended, require_bound_session


def _directory(root: Path, run: WorkflowRun) -> Path:
    if (
        run.pipeline not in RESULT_MODELS
        or not run.owner
        or Path(run.owner).name != run.owner
        or run.owner == ".."
    ):
        raise ValueError("Invalid decision owner")
    return get_cortex_path(root, CortexResourceType.SESSION) / run.owner / run.pipeline


def _target(run: WorkflowRun, approve: str, revise: str | None) -> GateTarget:
    phases = RESULT_MODELS[run.pipeline]
    if (
        approve == revise
        or approve not in phases
        or (revise is not None and revise not in phases)
    ):
        raise ValueError("Unknown workflow branch")
    if approve in run.latest_by_phase() or revise in run.latest_by_phase():
        raise ValueError("Cannot replay published work")
    current = run.events[-1]
    return GateTarget(
        run_id=run.run_id,
        step_id=current.step_id,
        attempt_id=current.attempt_id,
        identity=digest(run.identity.model_dump(mode="json")),
        approve_phase=approve,
        revision_phase=revise,
    )


def _route(runs: list[WorkflowRun], wait: WaitRequest) -> GateRoute:
    child = runs[0]
    if wait.command != WaitAction.WAIT or bool(wait.parent_phase) != (len(runs) == 2):
        raise ValueError("Inconsistent wait")
    if child.identity.scope_digest and child.identity.scope_digest != digest(
        wait.scope.strip()
    ):
        raise ValueError("Wrong scope")
    parent = _target(runs[1], wait.parent_phase, None) if wait.parent_phase else None
    return GateRoute(
        child=_target(child, wait.approve_phase, wait.revision_phase), parent=parent
    )


def _load_runs(
    root: Path, pipeline: str, key: str, parent: str | None
) -> list[WorkflowRun]:
    child = read_run(root, key)
    if child.pipeline != pipeline:
        raise ValueError("Wrong pipeline")
    runs = [child]
    if parent:
        other = read_run(root, parent)
        if other.owner != child.owner or other.pipeline == child.pipeline:
            raise ValueError("Unrelated parent")
        runs.append(other)
    return runs


def _validate(root: Path, run: WorkflowRun) -> None:
    if verify_run(root, _directory(root, run)) != run:
        raise ValueError("Workflow changed")
    if any(e.status != PhaseStatus.COMPLETED for e in run.latest_by_phase().values()):
        raise ValueError("Only completed work can be suspended")


@contextmanager
def decision_locks(root: Path, runs: list[WorkflowRun]) -> Iterator[sqlite3.Connection]:
    # AI: Stable lock order prevents inverted nested waits from deadlocking.
    with idle_workspace(root), ExitStack() as locks:
        for path in sorted(_directory(root, run) for run in runs):
            lock = path.with_name(f".{path.name}-publication")
            _ = locks.enter_context(pipeline_claim_lock(lock))
        store = ExperienceStoreCore(experience_db_path(root))
        for run in runs:
            _validate(root, run)
            session = experience_session_id(run.owner, run.pipeline)
            check_lineage(run, store.list_nodes(session))
        with decision_transaction(root) as db:
            if any(stored_run(db, run.run_id) != run for run in runs):
                raise ValueError("Stale workflow")
            yield db


def _checkpoint(
    db: sqlite3.Connection,
    runs: list[WorkflowRun],
    request: DecisionRequest,
    route: GateRoute,
) -> str:
    gate = WorkflowGate(
        route=route,
        subject=request.subject,
        request_id=request.request_id,
        request_digest=request.fingerprint(),
        round=request.round,
        started=request.created_at,
    )
    for run in runs:
        run.gates.append(gate)
        write_run(db, run)
    return json.dumps(
        {"status": "ok", "subject": request.subject.model_dump(), **gate.projection()}
    )


def _prepare(root: Path, runs: list[WorkflowRun], wait: WaitRequest) -> DecisionRequest:
    route = _route(runs, wait)
    if any(
        run.gate and (not run.gate.published or run.gate.state == PhaseStatus.REVISION)
        for run in runs
    ):
        raise ValueError("Existing gate")
    subject = DecisionSubject(
        run_id=wait.run_id,
        step_id=route.child.step_id,
        attempt_id=route.child.attempt_id,
        action=wait.action,
        scope=wait.scope,
    )
    plan = runs[0].identity.plan
    inputs = wait.inputs
    if plan:
        expected = str(Path(plan.location).relative_to(root))
        if inputs.plan and inputs.plan != expected:
            raise ValueError("Different plan")
        inputs = inputs.model_copy(update={"plan": expected})
    return DecisionRequest.capture(
        root, runs[0].pipeline, subject, inputs, workflow_binding=route.binding()
    )


def preview_wait(root: Path, pipeline: str, wait: WaitRequest) -> str:
    runs = _load_runs(root, pipeline, wait.run_id, wait.parent_run_id)
    for run in runs:
        _validate(root, run)
    route = _route(runs, wait)
    return json.dumps({"status": "ok", "would_wait": True, "route": route.binding()})


def _wait(root: Path, pipeline: str, wait: WaitRequest) -> str:
    runs = _load_runs(root, pipeline, wait.run_id, wait.parent_run_id)
    if require_bound_session(root) != runs[0].owner:
        raise ValueError("Wait requires current ownership")
    with decision_locks(root, runs) as db:
        request = _prepare(root, runs, wait)
        save_decision(db, request)
        return _checkpoint(db, runs, request, _route(runs, wait))


def _advance_gate(root: Path, pipeline: str, command: GateCommand) -> str:
    child = read_run(root, command.run_id)
    gate = active_gate(child, command)
    parent = gate.route.parent
    runs = _load_runs(root, pipeline, command.run_id, parent.run_id if parent else None)
    if child != runs[0]:
        raise ValueError("Concurrent decision")
    with decision_locks(root, runs) as db:
        for run in runs:
            if active_gate(run, command).route != gate.route:
                raise ValueError("Conflicting nested gates")
        bind_suspended(root, child.owner)
        return handle_wait(db, root, runs, command)


def dispatch_decision(root: Path, pipeline: str, data: str | None) -> str:
    try:
        raw: object = json.loads(data or "{}")
        if isinstance(raw, dict):
            from .decision_queue import QueueCommand, respond_to_queue

            action = cast(dict[str, object], raw).get("command")
            if action == QueueCommand.RESPOND:
                return respond_to_queue(root, pipeline, data or "{}")
            if action == WaitAction.WAIT:
                return _wait(
                    root.resolve(),
                    pipeline,
                    WaitRequest.model_validate_json(data or "{}"),
                )
            if action in (WaitAction.CONTINUE, WaitAction.RESUBMIT, WaitAction.REPLACE):
                return _advance_gate(
                    root.resolve(),
                    pipeline,
                    GateCommand.model_validate_json(data or "{}"),
                )
        return op_decision(root, pipeline, data)
    except (*RECOVERY_ERRORS, PipelineClaimLockTimeout, WorkspaceBusy):
        return json.dumps({"status": "error", "error": "workflow_decision_unavailable"})
