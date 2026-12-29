"""A fresh invocation needs new scope and independent, single-use authorization."""

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from cortex.core.operator_plan_holds import read_administrator_policy
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.experience.models import new_experience_id
from cortex.experience.workflow_history import WorkflowRun, read_run, save_run
from cortex.experience.workflow_identity import WorkflowOptions, digest
from cortex.experience.workflow_recovery import RECOVERY_ERRORS

from .pipeline_handoff_clock import now_iso
from .pipeline_handoff_io import atomic_write_json, state_path
from .pipeline_handoff_session import bind_session_id, live_sibling_owner_ids

_POLICY = Path("/etc/cortex-workflow-reruns.json")


class RerunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    scope: str = Field(min_length=1, max_length=512)
    approval_id: str = Field(min_length=1, max_length=128)
    workflow: WorkflowOptions = Field(default_factory=WorkflowOptions)


class RerunApproval(RerunRequest):
    project_root: str
    pipeline: str
    expires_at: datetime


def read_rerun_approvals() -> list[RerunApproval]:
    return TypeAdapter(list[RerunApproval]).validate_json(
        read_administrator_policy(_POLICY)
    )


def _authorize(root: Path, pipeline: str, request: RerunRequest) -> None:
    try:
        rows = read_rerun_approvals()
    except (ValueError, OSError) as exc:
        raise PermissionError("Missing trusted rerun authorization") from exc
    exact = [item for item in rows if item.approval_id == request.approval_id]
    if len(exact) != 1:
        raise PermissionError("Expected one matching rerun approval")
    approval = exact[0]
    if (
        approval.expires_at.tzinfo is None
        or approval.expires_at <= datetime.now(UTC)
        or approval.project_root != str(root.resolve())
        or approval.pipeline != pipeline
        or approval.model_dump(exclude={"project_root", "pipeline", "expires_at"})
        != request.model_dump()
    ):
        raise PermissionError("Rerun approval expired or mismatched")


def _start(root: Path, pipeline: str, request: RerunRequest) -> str:
    prior = read_run(root, request.run_id)
    if prior.pipeline != pipeline or prior.owner in live_sibling_owner_ids(root):
        raise ValueError("Wrong pipeline or live foreign owner")
    if (
        not request.scope.strip()
        or digest(request.scope.strip()) == prior.identity.scope_digest
    ):
        raise ValueError("New scope required")
    _authorize(root, pipeline, request)
    owner = new_experience_id()[:12]
    directory = get_cortex_path(root, CortexResourceType.SESSION) / owner / pipeline
    run = WorkflowRun.start(root, directory, request.workflow)
    run.rerun_of = prior.run_id
    run.identity.scope_digest = digest(request.scope.strip())
    # AI: unique rerun_of consumes this grant before exposing a new identity.
    save_run(root, run)
    directory.mkdir(parents=True, exist_ok=False)
    state: dict[str, object] = {
        "session_id": owner,
        "pipeline": pipeline,
        "started_at": now_iso(),
        "workflow_run_id": run.run_id,
        "phases": {},
    }
    atomic_write_json(state_path(directory), state)
    if bind_session_id(root, owner, fresh=True) != owner:
        raise ValueError("Cannot claim new run")
    return json.dumps({"status": "ok", "session_id": owner, "run_id": run.run_id})


def rerun(root: Path, pipeline: str, data: str | None) -> str:
    try:
        request = RerunRequest.model_validate_json(data or "{}")
        return _start(root, pipeline, request)
    except sqlite3.IntegrityError:
        return json.dumps({"status": "error", "error": "Rerun approval already used"})
    except RECOVERY_ERRORS as exc:
        return json.dumps({"status": "error", "error": str(exc)})
