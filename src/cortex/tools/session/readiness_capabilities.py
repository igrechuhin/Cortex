"""Inspect the live tool registry and built-in workflow contracts without dispatch."""

from __future__ import annotations

from pydantic import BaseModel

from cortex.core.models import PlanToolOperation
from cortex.experience.workflow_activity import TOOLS
from cortex.server import mcp

from .phase_contracts import RESULT_MODELS, phase_guidance
from .pipeline_handoff_validation import validate_phase, validate_pipeline
from .readiness import Finding, compare

_REQUIRED_TOOLS = frozenset(
    {
        "session",
        "plan",
        "pipeline_handoff",
        "manage_file",
        "update_memory_bank",
        "run_quality_gate",
        "run_docs_gate",
        "autofix",
    }
)
_REQUIRED_HANDOFF = (
    "init",
    "contract",
    "read",
    "write",
    "write_task",
    "verify_result",
    "replay_result",
    "mark_running",
    "resume",
    "clear",
)
_REQUIRED_PLAN = ("graph", "get", "enrich", "complete")
# AI: use the loaded contract vocabulary as the baseline. Compare it with
# what validation and guidance actually accept, without publishing a test result.
_REQUIRED_PHASES = {key: tuple(values) for key, values in RESULT_MODELS.items()}


def _check(
    label: str,
    required: tuple[str, ...],
    available: set[str] | None,
    evidence: str,
) -> Finding:
    observed = None
    if available is not None:
        missing = [name for name in required if name not in available]
        observed = "missing " + ", ".join(missing) if missing else "available"
    return compare(
        label,
        observed,
        "available",
        evidence,
        "Check enabled tools and align the running Cortex build with the workflow.",
    )


def _phases(pipeline: str, required: tuple[str, ...]) -> Finding:
    available: set[str] = set()
    for phase in required:
        if validate_pipeline(pipeline) or validate_phase(phase):
            continue
        try:
            _ = phase_guidance(pipeline, phase)
        except ValueError:
            continue
        available.add(phase)
    return _check(f"{pipeline} phases", required, available, "phase contracts")


class Capabilities(BaseModel):
    tools: set[str] | None
    handoff: set[str]
    plan: set[str]

    @classmethod
    async def inspect(cls) -> Capabilities:
        from .pipeline_handoff import PipelineHandoffOperation

        try:
            # AI: list locally registered tools. Never call a workflow, expose
            # extension names, or interpret failed inventory discovery as absence.
            tools = {tool.name for tool in await mcp.list_tools()}
        except Exception:
            tools = None
        return cls(
            tools=tools,
            handoff={op.value for op in PipelineHandoffOperation},
            plan={op.value for op in PlanToolOperation},
        )

    def findings(self) -> list[Finding]:
        allowed = TOOLS | {"pipeline_handoff"}
        tools = None if self.tools is None else self.tools & allowed
        required = tuple(sorted(_REQUIRED_TOOLS))
        results = [
            _check("workflow tools", required, tools, "local MCP registry"),
            _check(
                "handoff operations",
                _REQUIRED_HANDOFF,
                self.handoff,
                "handoff dispatch",
            ),
            _check("plan operations", _REQUIRED_PLAN, self.plan, "plan dispatch"),
        ]
        results.extend(
            _phases(name, phases) for name, phases in _REQUIRED_PHASES.items()
        )
        return results
