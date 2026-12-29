"""Passive workflow decisions, routed before manager and run initialization."""

from __future__ import annotations

import asyncio
import inspect
import json
import subprocess
from collections.abc import Awaitable, Callable
from enum import StrEnum
from functools import wraps
from pathlib import Path
from typing import cast

from pydantic import BaseModel, ConfigDict, Field, ValidationError, computed_field

from cortex.core.constants import MCP_TOOL_TIMEOUT_FAST
from cortex.core.context_logging import MCPContext
from cortex.core.project_root_resolver import resolve_project_root_passively
from cortex.experience.workflow_identity import (
    WorkflowIdentity,
    WorkflowOptions,
    digest,
)
from cortex.experience.workflow_wait import WaitRequest


class Preparation(StrEnum):
    STAGED = "staged"
    ALL = "all"
    PATHS = "paths"


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    wait: WaitRequest | None = None
    plan_slug: str | None = Field(default=None, min_length=1, max_length=255)
    scope: Preparation = Preparation.STAGED
    paths: list[str] = Field(default_factory=list)
    skips: dict[str, str] = Field(default_factory=dict)
    workflow: WorkflowOptions = Field(default_factory=WorkflowOptions)

    def validate_for(self, pipeline: str) -> None:
        if pipeline == "implement":
            if self.model_fields_set.intersection({"scope", "paths"}):
                raise ValueError("Only Commit accepts preparation scope or paths")
        elif pipeline == "commit":
            if (
                self.plan_slug
                or self.skips
                or bool(self.paths) != (self.scope == Preparation.PATHS)
            ):
                raise ValueError("Commit needs paths only for paths scope and no skips")
            for path in self.paths:
                if (
                    not path.strip()
                    or Path(path).is_absolute()
                    or ".." in Path(path).parts
                ):
                    raise ValueError("Expected project-relative preparation paths")
        else:
            raise ValueError("Preview requires pipeline implement or commit")


class Finding(StrEnum):
    OBSERVED = "observed"
    CONDITIONAL = "conditional"
    UNAVAILABLE = "unavailable"


class Decision(BaseModel):
    decision: str
    reason: str
    evidence: str
    status: Finding = Finding.OBSERVED


class WorkflowPreview(BaseModel):
    """A snapshot grants no permission, makes no reservation and cannot be replayed."""

    status: str = "ok"
    pipeline: str
    workflow_digest: str = ""
    candidate: str | None
    scope: str
    selected_plan: str | None = None
    staged_paths: list[str] = Field(default_factory=list)
    preparation_paths: list[str] = Field(default_factory=list)
    checks: list[str] = Field(default_factory=list)
    decisions: list[Decision] = Field(default_factory=list[Decision])
    side_effects_if_executed: list[str] = Field(default_factory=list)
    authority: str = (
        "Preview grants no authority. Commit and push each need separate approval."
    )

    def explain(
        self,
        decision: str,
        reason: str,
        evidence: str,
        status: Finding = Finding.OBSERVED,
    ) -> None:
        self.decisions.append(
            Decision(decision=decision, reason=reason, evidence=evidence, status=status)
        )

    @computed_field
    @property
    def text(self) -> str:
        lines = [f"{self.pipeline} ({self.scope}) {self.workflow_digest}"]
        if self.candidate:
            lines.append(f"Candidate {self.candidate}")
        if self.staged_paths:
            lines.append("Staged " + ", ".join(self.staged_paths))
        if self.preparation_paths:
            lines.append("Preparation " + ", ".join(self.preparation_paths))
        if self.checks:
            lines.append("Ordered checks " + ", ".join(self.checks))
        lines.extend(
            f"[{item.status}] {item.decision} — {item.reason} ({item.evidence})"
            for item in self.decisions
        )
        if self.side_effects_if_executed:
            lines.append("If executed, " + ", ".join(self.side_effects_if_executed))
        return "\n".join([*lines, self.authority])


def _explain(
    root: Path,
    result: WorkflowPreview,
    request: PreviewRequest,
    identity: WorkflowIdentity,
) -> None:
    if result.pipeline == "implement":
        from .selection_preview import explain_selection

        explain_selection(root, result, request, identity)
    else:
        from .commit_preview import explain_commit

        explain_commit(root, result, request)


def _preview(root: Path, pipeline: str, data: object) -> str:
    try:
        request = (
            PreviewRequest.model_validate_json(data)
            if isinstance(data, str)
            else PreviewRequest.model_validate_json(
                json.dumps({} if data is None else data)
            )
        )
        if request.wait and request.model_fields_set == {"wait"}:
            from .workflow_decision import preview_wait

            return preview_wait(root, pipeline, request.wait)
        if request.wait:
            raise ValueError("Preview a wait separately")
        request.validate_for(pipeline)
        identity = WorkflowIdentity.capture(root, pipeline, request.workflow)
        result = WorkflowPreview(
            pipeline=pipeline,
            candidate=identity.candidate,
            scope=request.scope,
        )
        _explain(root, result, request, identity)
        result.workflow_digest = digest(identity.model_dump(mode="json"))
        identity.check(root, pipeline)
        return result.model_dump_json()
    except ValidationError as exc:
        return json.dumps({"status": "error", "reason": str(exc)})
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        return json.dumps({"status": "unavailable", "reason": str(exc)})


async def _snapshot_preview(arguments: dict[str, object]) -> str:
    from .pipeline_handoff_io import op_rollback

    snapshot_id = arguments.get("snapshot_id")
    if not isinstance(snapshot_id, str) or any(
        arguments.get(key) is not None for key in ("phase", "paths", "data")
    ):
        return json.dumps(
            {"status": "error", "reason": "Use only pipeline and snapshot_id"}
        )
    ctx = cast(MCPContext | None, arguments.get("ctx"))
    async with asyncio.timeout(MCP_TOOL_TIMEOUT_FAST):
        root = await resolve_project_root_passively(None, ctx)
        return await asyncio.to_thread(
            op_rollback,
            root,
            snapshot_id,
            str(arguments.get("pipeline", "default")),
            preview=True,
        )


async def _dispatch_passive(operation: str, arguments: dict[str, object]) -> str:
    # AI: managers and telemetry both write to the workspace. Explicit preview
    # cannot accept a nested routing override, even on a client with stale state.
    if any(arguments.get(key) is not None for key in ("phase", "paths", "snapshot_id")):
        return json.dumps({"status": "error", "reason": "Use only pipeline and data"})
    ctx = cast(MCPContext | None, arguments.get("ctx"))
    async with asyncio.timeout(MCP_TOOL_TIMEOUT_FAST):
        if operation == "diagnose":
            if (
                arguments.get("pipeline", "default") != "default"
                or arguments.get("data") is not None
            ):
                return json.dumps({"status": "error", "reason": "Use only operation"})
            from .environment_readiness import diagnose

            return await diagnose()
        root = await resolve_project_root_passively(None, ctx)
        if operation == "queue":
            from .decision_queue import read_queue

            return await asyncio.to_thread(read_queue, root, arguments.get("data"))
        from .timeline import timeline

        return await asyncio.to_thread(
            timeline if operation == "timeline" else _preview,
            root,
            str(arguments.get("pipeline")),
            arguments.get("data"),
        )


def route_passive[**P](
    func: Callable[P, Awaitable[str]],
) -> Callable[P, Awaitable[str]]:
    """Keep explicit passive reads out of usage telemetry and stateful legacy routing."""
    signature = inspect.signature(func)

    @wraps(func)
    async def wrapper(*args: P.args, **kwargs: P.kwargs) -> str:
        operation = kwargs.get("operation", args[0] if args else None)
        if operation not in ("preview", "timeline", "diagnose", "queue"):
            return await func(*args, **kwargs)
        arguments = signature.bind(*args, **kwargs).arguments
        if operation == "preview" and arguments.get("snapshot_id") is not None:
            return await _snapshot_preview(arguments)
        return await _dispatch_passive(str(operation), arguments)

    return wrapper
