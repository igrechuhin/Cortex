"""Real recovery observations for each distinct worker and owner projection."""

from __future__ import annotations

import json
from datetime import timedelta
from itertools import product
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pydantic import BaseModel

from cortex.experience.resume import build_resume_plan
from cortex.experience.workflow_history import WorkflowRun, read_run
from cortex.experience.workflow_recovery import safe_to_adopt
from cortex.tools.execution import pre_commit_workspace as workspace
from cortex.tools.execution.session_paths import session_dir
from cortex.tools.session.pipeline_handoff_io import (
    op_init,
    op_mark_running,
    op_write_result,
)
from cortex.tools.session.pipeline_handoff_resume import resume_exact
from tests.workflows.recovery_handlers import (
    FinalRequest,
    phase_observation,
    recover_publication,
)
from tests.workflows.recovery_trial import Event, Fault, State, WorkerState

_WORKER = '{"create_path":"unused.txt"}'
_PIPELINE = "implement"


def _start_workflow(root: Path) -> WorkflowRun:
    options = {"workflow": {"retry_limit": 1, "timeout_seconds": 300}}
    start = op_init(root, _PIPELINE, json.dumps(options))
    data = '{"status":"complete","selected_step":"fixture"}'
    _ = op_write_result(root, _PIPELINE, "select", data)
    _ = op_mark_running(root, _PIPELINE, "code", _WORKER)
    # BELIEF: a successful fresh init names the execution that owns these events.
    run = read_run(root, str(json.loads(start)["run_id"]))
    assert [event.phase for event in run.events] == ["select", "code"]
    return run


def _can_transfer(
    root: Path, run: WorkflowRun, live: bool, lost: bool, expired: bool
) -> bool:
    now = run.started_at + timedelta(seconds=301 if expired else 1)
    exclusions = frozenset[str]() if lost else frozenset({run.owner})
    with patch("cortex.experience.workflow_attempt.worker_alive", return_value=live):
        plan = build_resume_plan(
            root, run.owner, _PIPELINE, now=now, excluded_owners=exclusions
        )
        return (
            plan.resumable
            and plan.run_id == run.run_id
            and safe_to_adopt(root, run.owner, _PIPELINE)
        )


def _transfer(root: Path, run: WorkflowRun, scope: pytest.MonkeyPatch) -> int:
    # AI: the successor inherits the pipeline identity only after exact adoption.
    scope.delenv("CORTEX_PIPELINE_SESSION_ID")
    scope.setattr(
        "cortex.experience.workflow_attempt.worker_alive", MagicMock(return_value=False)
    )
    result = resume_exact(root, _PIPELINE, {"run_id": run.run_id})
    # BELIEF: exact resume exposes the original session and the interrupted frontier.
    assert json.loads(result)["resumable"], result
    _ = op_mark_running(root, _PIPELINE, "code", _WORKER)
    last = read_run(root, run.run_id).events[-1]
    assert last.attempt_id != run.events[-1].attempt_id
    assert last.step_id == run.events[-1].step_id and not last.retry_remaining
    return last.ordinal


def _ownership(root: Path, competing: bool) -> str:
    with patch.object(workspace, "current_owner", return_value="a" * 64):
        with workspace.workspace_lease(root, "a" * 12):
            if competing:
                try:
                    with patch.object(
                        workspace, "current_owner", return_value="b" * 64
                    ):
                        with workspace.workspace_lease(root, "b" * 12):
                            return "B"
                except workspace.WorkspaceBusy:
                    pass
            record = session_dir(root) / "quality-worker-lease.json"
            lease = workspace.WorkspaceLease.model_validate_json(record.read_bytes())
            return lease.owner[0].upper()


class Observer(BaseModel):
    root: Path
    initial: int
    retry: int
    transfers: dict[tuple[bool, bool, bool], bool]

    @classmethod
    def from_run(cls, root: Path) -> Observer:
        root = root.resolve()
        with pytest.MonkeyPatch.context() as scope:
            scope.setenv("CORTEX_PIPELINE_SESSION_ID", "fixture")
            scope.setenv("CORTEX_EXPERIENCE_RECORDING", "1")
            scope.setenv("XDG_STATE_HOME", str(root / "local-state"))
            run = _start_workflow(root)
            transfers = {
                (live, lost, expired): _can_transfer(root, run, live, lost, expired)
                for live, lost, expired in product((True, False), repeat=3)
            }
            retry = _transfer(root, run, scope)
            return cls(
                root=root,
                initial=run.events[-1].ordinal,
                retry=retry,
                transfers=transfers,
            )

    async def observe(self, state: State, event: Event, fault: Fault) -> State:
        if event in (Event.CLAIM, Event.COMPETE):
            return State(owner=_ownership(self.root, event == Event.COMPETE))
        if event in (Event.START, Event.RETRY):
            ordinal = self.initial if event == Event.START else self.retry
            return state.model_copy(
                update={"attempt": ordinal, "worker": WorkerState.RUNNING}
            )
        if event == Event.ADOPT:
            key = (state.worker == WorkerState.RUNNING, state.owner_lost, state.expired)
            if self.transfers[key]:
                return state.model_copy(update={"owner": "B", "owner_lost": False})
            return state
        if event in (Event.FINISH, Event.FOREIGN, Event.OLD):
            return await FinalRequest(self.root, state.owner).finish(
                state, event, fault
            )
        if event == Event.COMMIT:
            return await FinalRequest(self.root, state.owner).request_commit(
                state, fault
            )
        if event == Event.REPLAY:
            return recover_publication(self.root, state)
        return _environment(self.root, state, event)


def _environment(root: Path, state: State, event: Event) -> State:
    # AI: transport, clock and process changes are input events, not permissions.
    if event == Event.TIMEOUT:
        return state.model_copy(update={"worker": WorkerState.STOPPED})
    changes = {
        Event.LOSE_REPLY: "reply_lost",
        Event.EXPIRE: "expired",
        Event.LOSE_OWNER: "owner_lost",
        Event.DRIFT: "changed",
    }
    if event in changes:
        return state.model_copy(update={changes[event]: True})
    return state.model_copy(update={"phases": phase_observation(root, event)})
