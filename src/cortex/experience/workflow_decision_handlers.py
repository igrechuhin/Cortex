"""Verified outcome handlers. Their only effects are durable branch selections."""

import json
import sqlite3
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from cortex.core.phase_outcomes import PhaseStatus
from cortex.experience.decision_authority import (
    DecisionId,
    Verdict,
    decision_time,
    protected_feedback,
)
from cortex.experience.decision_evidence import ReviewInputs
from cortex.experience.decision_store import ReviewState, stored_decision
from cortex.experience.decisions import (
    DecisionCommand,
    DecisionOperation,
    process_decision,
)
from cortex.experience.workflow_history import WorkflowRun, write_run
from cortex.experience.workflow_identity import digest
from cortex.experience.workflow_wait import WaitAction, WorkflowGate


class GateCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    command: WaitAction
    run_id: DecisionId
    request_id: DecisionId
    inputs: ReviewInputs | None = None


def active_gate(run: WorkflowRun, command: GateCommand) -> WorkflowGate:
    gate = run.gate
    if gate is None or gate.request_id != command.request_id:
        raise ValueError("Stale decision")
    route = gate.route
    target = route.child if run.run_id == route.child.run_id else route.parent
    if (
        command.run_id != route.child.run_id
        or not target
        or target.run_id != run.run_id
        or target.identity != digest(run.identity.model_dump(mode="json"))
        or not any(
            e.attempt_id == target.attempt_id and e.step_id == target.step_id
            for e in run.events
        )
    ):
        raise ValueError("Wrong decision route")
    return gate


def _apply(
    db: sqlite3.Connection,
    run: WorkflowRun,
    command: GateCommand,
    verdict: Verdict,
    receipt: str,
) -> None:
    gate = active_gate(run, command)
    if gate.receipt or gate.state != PhaseStatus.WAITING:
        raise ValueError("Branch already selected")
    route = gate.route
    child = run.run_id == route.child.run_id
    target = route.child if child else route.parent
    if target is None:
        raise ValueError("Wrong decision target")
    if verdict == Verdict.REVISE and not child:
        return
    gate.receipt = receipt
    gate.ended = decision_time()
    if verdict == Verdict.APPROVE:
        gate.state = PhaseStatus.PENDING
        gate.next_phase = target.approve_phase
    elif verdict == Verdict.REVISE:
        gate.state = PhaseStatus.REVISION
        gate.next_phase = target.revision_phase
    else:
        gate.state = PhaseStatus.REJECTED
    write_run(db, run)


def _continue(
    db: sqlite3.Connection,
    root: Path,
    runs: list[WorkflowRun],
    command: GateCommand,
    gate: WorkflowGate,
) -> str:
    if command.inputs:
        raise ValueError("Cannot change decision inputs")
    result = _process(db, root, runs[0], gate, DecisionOperation.CONSUME)
    if json.loads(result)["status"] == "error":
        return result
    saved = stored_decision(db, gate.request_id)
    if not saved or not saved[1].answer or not saved[1].receipt:
        raise ValueError("Missing decision receipt")
    answer = saved[1].answer
    feedback = None
    if answer.verdict == Verdict.REVISE:
        feedback = protected_feedback(
            root, gate.request_id, gate.request_digest, answer, optional=True
        )
    for run in runs:
        _apply(db, run, command, answer.verdict, saved[1].receipt)
    response = {"status": "ok", "dispatched": True, **gate.projection()}
    if feedback:
        response["feedback"] = feedback
    return json.dumps(response)


def _process(
    db: sqlite3.Connection,
    root: Path,
    run: WorkflowRun,
    gate: WorkflowGate,
    operation: DecisionOperation,
    inputs: ReviewInputs | None = None,
) -> str:
    decision = DecisionCommand(
        command=operation,
        subject=gate.subject,
        request_id=gate.request_id,
        inputs=inputs,
    )
    return process_decision(
        db, root, run.pipeline, decision, workflow_binding=gate.route.binding()
    )


def _replace_action(command: GateCommand, gate: WorkflowGate) -> DecisionOperation:
    if command.command == WaitAction.RESUBMIT:
        if gate.state != PhaseStatus.REVISION or not gate.published:
            raise ValueError("Revision still unresolved")
        return DecisionOperation.REVISE
    if gate.receipt:
        raise ValueError("Cannot replace a consumed decision")
    return DecisionOperation.REFRESH


def replace_gate(
    db: sqlite3.Connection,
    root: Path,
    runs: list[WorkflowRun],
    command: GateCommand,
    gate: WorkflowGate,
) -> str:
    operation = _replace_action(command, gate)
    result = _process(db, root, runs[0], gate, operation, command.inputs)
    record = json.loads(result)
    if record["status"] == "error":
        return result
    for run in runs:
        prior = active_gate(run, command)
        start = decision_time()
        prior.ended = prior.ended or start
        replacement = WorkflowGate(
            route=gate.route,
            subject=gate.subject,
            request_id=record["request_id"],
            request_digest=record["request_digest"],
            round=record["round"],
            started=start,
        )
        run.gates.append(replacement)
        write_run(db, run)
    return result


def handle_wait(
    db: sqlite3.Connection, root: Path, runs: list[WorkflowRun], command: GateCommand
) -> str:
    gate = active_gate(runs[0], command)
    saved = stored_decision(db, gate.request_id)
    if (
        not saved
        or saved[0].fingerprint() != gate.request_digest
        or saved[0].workflow_binding != gate.route.binding()
    ):
        raise ValueError("Invalid decision checkpoint")
    if command.command != WaitAction.CONTINUE:
        return replace_gate(db, root, runs, command, gate)
    if gate.receipt:
        # AI: Reconcile a lost response without reissuing feedback, receipt or dispatch.
        if saved[1].state != ReviewState.CONSUMED or saved[1].receipt != gate.receipt:
            raise ValueError("Unresolved decision effect")
        return json.dumps({"status": "ok", "dispatched": False, **gate.projection()})
    if saved[1].state == ReviewState.PENDING:
        return json.dumps({"status": "ok", "dispatched": False, **gate.projection()})
    return _continue(db, root, runs, command, gate)
