"""Verify durable execution inputs and phase evidence without claiming ownership."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from datetime import datetime
from pathlib import Path
from typing import cast

from pydantic import BaseModel

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.phase_outcomes import PhaseStatus
from cortex.experience.frontier import run_window
from cortex.experience.lifecycle import phase_from_label
from cortex.experience.models import ExperienceNode
from cortex.experience.workflow_attempt import AttemptState, Transition, Worker
from cortex.experience.workflow_history import (
    WorkflowRun,
    current_run,
    history_digest,
    read_manifest,
    read_run,
)
from cortex.experience.workflow_identity import digest

RECOVERY_ERRORS = (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError)


class RecoveryDetails(BaseModel):
    run_id: str | None = None
    step_id: str | None = None
    attempt_id: str | None = None
    attempt_ordinal: int | None = None
    recovery_state: AttemptState | None = None
    retry_remaining: int | None = None
    timeout_remaining: float | None = None
    gate: dict[str, object] | None = None
    decision: str | None = None
    evidence: str | None = None

    @classmethod
    def describe(cls, run: WorkflowRun, now: datetime | None = None) -> RecoveryDetails:
        details = cls(run_id=run.run_id, timeout_remaining=run.remaining_seconds(now))
        if run.events:
            last = run.events[-1]
            details.step_id = last.step_id
            details.attempt_id = last.attempt_id
            details.attempt_ordinal = last.ordinal
            details.recovery_state = last.state()
            details.retry_remaining = last.retry_remaining
            details.decision = last.decision
            details.evidence = last.evidence
        if run.gate:
            details.gate = run.gate.projection()
            if not run.gate.published:
                details.recovery_state = AttemptState(run.gate.state.value)
                details.decision = run.gate.state.value
        return details


def inspect_run(root: Path, pipeline: str, run_id: str) -> str:
    """Read directly by execution ID. Never claim, migrate or sweep expired runs."""
    try:
        run = read_run(root, run_id)
        if run.pipeline != pipeline:
            raise ValueError("Workflow pipeline mismatch")
        details = RecoveryDetails.describe(run)
        return json.dumps(
            {
                "status": "ok",
                "session_id": run.owner,
                "observed_phases": {
                    name: item.state() for name, item in run.latest_by_phase().items()
                },
                **details.model_dump(mode="json"),
            }
        )
    except RECOVERY_ERRORS as exc:
        return json.dumps({"status": "error", "error": str(exc)})


def _check_projection(
    directory: Path, state: dict[str, object], run: WorkflowRun
) -> None:
    phases = state.get("phases")
    if not isinstance(phases, dict) or set(cast(dict[str, object], phases)) != set(
        run.latest_by_phase()
    ):
        raise ValueError("Phase projection differs from workflow history")
    if run.config_digest != digest(state.get("config")):
        raise ValueError("Workflow configuration changed")
    if run.log_digest != history_digest(directory, len(run.events)):
        raise ValueError("Phase log or receipt conflict")
    for phase, event in run.latest_by_phase().items():
        persisted = json.loads((directory / f"{phase}-result.json").read_bytes())
        projection = cast(dict[str, object], phases)[phase]
        if digest(projection) != event.evidence or digest(persisted) != event.evidence:
            raise ValueError(f"Conflicting phase evidence for {phase}")
        if phase == "select" and event.status == PhaseStatus.COMPLETED:
            _ = run.identity.validate_scope(persisted)
            if persisted.get("plan_file") and not run.identity.plan:
                raise ValueError("Missing selected plan identity")


def guard_workflow(root: Path, directory: Path, phase: str | None = None) -> None:
    """A normal write cannot authorize a pending, rejected or different branch."""
    if (directory / "pipeline.json").is_file():
        state = read_manifest(directory)
        if state.get("workflow_run_id"):
            run = current_run(root, directory, state)
            gate = run.gate
            if not gate:
                return
            if not gate.published:
                if not phase or gate.next_phase != phase:
                    raise ValueError(gate.state.value)
                _ = verify_run(root, directory)
            elif gate.state == PhaseStatus.REVISION:
                raise ValueError("Resubmit the revision for review")
            elif phase and phase in run.latest_by_phase():
                raise ValueError("Cannot repeat previous work")


def check_selection(root: Path, directory: Path, payload: dict[str, object]) -> None:
    """Check an existing authorized scope before writing a selection event."""
    if not (directory / "pipeline.json").exists():
        return
    state = read_manifest(directory)
    if state.get("workflow_run_id"):
        run = current_run(root, directory, state)
        _ = run.identity.validate_scope(payload)


def check_lineage(run: WorkflowRun, nodes: list[ExperienceNode]) -> None:
    observed = [
        (node.id, phase, node.status.value)
        for node in run_window(nodes)
        if (phase := phase_from_label(node.label)) is not None
    ]
    expected = [
        (event.node_id, event.phase, event.status.value) for event in run.events
    ]
    if observed != expected:
        raise ValueError("Recorded decisions differ from phase nodes")


def verify_run(root: Path, directory: Path, now: datetime | None = None) -> WorkflowRun:
    if not (directory / "pipeline.json").is_file():
        raise ValueError("Legacy or missing workflow manifest")
    state = read_manifest(directory)
    run = current_run(root, directory, state)
    if not run.events:
        raise ValueError("Missing transition evidence")
    if run.remaining_seconds(now) <= 0:
        raise ValueError("Workflow timeout expired")
    run.identity.check(root, run.pipeline, directory)
    _check_projection(directory, state, run)
    return run


def _verify_interruption(root: Path, run: WorkflowRun, event: Transition) -> None:
    if event.state() == AttemptState.RUNNING:
        raise ValueError("Worker still active")
    if not event.retry_remaining:
        raise ValueError("Retry budget exhausted")
    # AI: publication evidence cannot authorize a second Git operation.
    if run.pipeline == "commit":
        raise ValueError("Reconcile ordered commit receipt before retry")
    event.worker.verify_output(root.resolve())


def check_continuation(root: Path, run: WorkflowRun) -> None:
    if run.gate and run.gate.state in (PhaseStatus.WAITING, PhaseStatus.REJECTED):
        raise ValueError(run.gate.state.value)
    if run.gate and run.gate.state == PhaseStatus.REVISION and run.gate.published:
        raise ValueError("Resubmit the revision for review")
    for event in run.latest_by_phase().values():
        if event.status == PhaseStatus.FAILED:
            raise ValueError("Phase failed. Run the fix path before resuming")
        if event.status == PhaseStatus.RUNNING:
            if event != run.events[-1]:
                raise ValueError("Unresolved earlier worker")
            _verify_interruption(root, run, event)


def check_retry(root: Path, directory: Path, phase: str, worker: Worker) -> None:
    if not (directory / "pipeline.json").exists():
        return
    state = read_manifest(directory)
    if not state.get("workflow_run_id"):
        return
    run = current_run(root, directory, state)
    previous = run.latest_by_phase().get(phase)
    if not previous:
        # AI: A newly opened phase must not consume stale host inputs simply
        # because its own worker has no previous attempt.
        _ = run.identity.check_sources(root, run.pipeline, directory)
        return
    _ = verify_run(root, directory)
    if previous.status == PhaseStatus.COMPLETED and previous.worker.create_path:
        raise ValueError("Completed effect cannot be repeated")
    if previous.status == PhaseStatus.RUNNING:
        check_continuation(root, run)
    if previous.worker.create_path != worker.create_path:
        raise ValueError("Retry output differs from original effect")
    if previous.retry_remaining == 0:
        raise ValueError("Retry budget exhausted")


def safe_to_adopt(root: Path, owner: str, pipeline: str) -> bool:
    directory = get_cortex_path(root, CortexResourceType.SESSION) / owner / pipeline
    try:
        from cortex.experience.recorder import experience_db_path, experience_session_id
        from cortex.experience.store_core import ExperienceStoreCore

        run = verify_run(root, directory)
        store = ExperienceStoreCore(experience_db_path(root))
        check_lineage(run, store.list_nodes(experience_session_id(owner, pipeline)))
        check_continuation(root, run)
        return True
    except RECOVERY_ERRORS:
        return False
