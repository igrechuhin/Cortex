"""Check the responding Cortex server before a dependent workflow write."""

import asyncio

from mcp import ClientSession
from mcp.types import CallToolResult, ReadResourceResult, TextResourceContents
from pydantic import Field

from cortex.core.constants import MCP_TOOL_TIMEOUT_FAST
from cortex.core.models import OperationStatus
from cortex.tools.models_base import StrictBaseModel
from cortex.tools.session.connection_models import MCPHealthCheckResponse
from cortex.tools.session.phase_contracts import RESULT_MODELS
from cortex.tools.session.runtime_capabilities import (
    Digest,
    Revision,
    RuntimeEvidence,
    contract_digest,
)

HEALTH_URI = "cortex://health/connection"
_NO_EXTRA_OPERATIONS: frozenset[str] = frozenset()
_REMEDY = "Check the configured Cortex executable and reconnect to a compatible build."


class WorkflowRequirements(StrictBaseModel):
    """Build pins are optional. Requirements come from the client alone."""

    build: Digest | None = None
    revision: Revision | None = None
    handoff: frozenset[str] = Field(default_factory=frozenset[str])
    plan: frozenset[str] = Field(default_factory=frozenset[str])
    phases: dict[str, Digest] = Field(default_factory=dict[str, Digest])

    def check(self, runtime: RuntimeEvidence) -> None:
        """Reject only missing or incompatible inputs to the intended operation."""
        _require_pin("build", self.build, runtime.build)
        _require_pin("revision", self.revision, runtime.revision)
        surface = runtime.surface
        if surface.tools is None:
            raise RuntimeError(f"Unknown tool inventory. {_REMEDY}")
        if self.handoff or self.phases:
            _require_member("tool", "pipeline_handoff", surface.tools)
            for name in sorted(self.handoff):
                _require_member("handoff operation", name, surface.handoff)
        if self.plan:
            _require_member("tool", "plan", surface.tools)
            for name in sorted(self.plan):
                _require_member("plan operation", name, surface.plan)
        for key, expected in self.phases.items():
            _require_pin(f"phase contract {key}", expected, surface.phases.get(key))


def _require_member(kind: str, name: str, available: list[str]) -> None:
    if name not in available:
        raise RuntimeError(f"Missing {kind} {name}. {_REMEDY}")


def _require_pin(kind: str, expected: str | None, observed: str | None) -> None:
    if expected is not None and observed != expected:
        issue = "Unknown" if observed is None else "Incompatible"
        raise RuntimeError(f"{issue} {kind}. {_REMEDY}")


async def require_runtime(
    session: ClientSession, requirements: WorkflowRequirements
) -> RuntimeEvidence:
    """Read existing health first. Never probe by dispatching an unknown operation."""
    try:
        async with asyncio.timeout(MCP_TOOL_TIMEOUT_FAST):
            reply = await session.read_resource(HEALTH_URI)
    except Exception:
        raise RuntimeError(f"Unknown Cortex health response. {_REMEDY}") from None
    runtime = checked_health(reply)
    requirements.check(runtime)
    return runtime


def checked_health(reply: ReadResourceResult) -> RuntimeEvidence:
    """Validate the same health envelope for both SDK sessions and managed stdio."""
    try:
        if len(reply.contents) != 1:
            raise ValueError
        item = reply.contents[0]
        if (
            not isinstance(item, TextResourceContents)
            or str(item.uri) != HEALTH_URI
            or len(item.text.encode()) > 16384
        ):
            raise ValueError
        response = MCPHealthCheckResponse.model_validate_json(item.text, strict=True)
    except Exception:
        # AI: protocol failures can contain arbitrary paths, source text or secrets.
        raise RuntimeError(f"Unknown Cortex health response. {_REMEDY}") from None
    if response.status != OperationStatus.SUCCESS or not response.health:
        raise RuntimeError(f"Unknown Cortex health. {_REMEDY}")
    if not response.health.healthy:
        raise RuntimeError(f"Unhealthy Cortex transport. {_REMEDY}")
    if not response.runtime:
        raise RuntimeError(f"Unknown runtime capabilities. {_REMEDY}")
    return response.runtime


async def start_workflow(
    session: ClientSession,
    pipeline: str,
    *,
    build: Digest | None = None,
    revision: Revision | None = None,
    operations: frozenset[str] = _NO_EXTRA_OPERATIONS,
) -> CallToolResult:
    """Initialize a built-in workflow only after checking its local contracts."""
    phases = RESULT_MODELS.get(pipeline)
    if not phases:
        raise ValueError("Unknown Cortex pipeline")
    requirements = WorkflowRequirements(
        build=build,
        revision=revision,
        handoff=operations | {"init", "read", "write", "write_task", "contract"},
        phases={
            f"{pipeline}/{phase}": contract_digest(pipeline, phase) for phase in phases
        },
    )
    _ = await require_runtime(session, requirements)
    return await session.call_tool(
        "pipeline_handoff", {"operation": "init", "pipeline": pipeline}
    )
