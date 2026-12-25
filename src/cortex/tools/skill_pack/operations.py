"""Agent Skill Pack discovery, loading, and execution (plan: agent-skills-and-composability).

Single MCP tool skill_pack(operation="discover"|"load"|"execute") for dynamic skill pack
discovery, loading, and workflow execution. Manifests are read from package resources
(cortex/resources/skills/*.json). Consolidated to keep tool count within
MAX_REGISTERED_TOOLS without raising the limit.
"""

import asyncio
import inspect
import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Literal, cast

from cortex.core.constants import MCP_TOOL_TIMEOUT_FAST
from cortex.core.mcp_stability import ensure_usage_context, mcp_tool_wrapper
from cortex.core.phase_outcomes import PhaseStatus, phase_outcome
from cortex.tools.response_builder import error_response, success_response
from cortex.tools.skill_pack.models import (
    PhaseResult,
    SkillPackManifest,
    SkillWorkflowPhase,
    SkillWorkflowResult,
)
from cortex.tools.skill_pack.scoring import PackScore, describe_match, rank_packs
from cortex.tools.skill_pack.workflow_bindings import (
    Inputs,
    Tool,
    bind_workflow,
    evaluate,
    lookup,
    split_source,
)
from cortex.tools.skill_pack.workflow_bindings import (
    installed_tools as _get_tool_registry,
)

logger = logging.getLogger(__name__)

NO_MATCH_REASON = (
    "No skill pack matched the task description; proceed with ordinary tool use"
)

_skills_dir: Path | None = None


def _get_skills_dir() -> Path:
    """Return the path to the skills manifest directory (package resources)."""
    global _skills_dir
    if _skills_dir is None:
        # cortex/tools/skill_pack/operations.py -> cortex/resources/skills
        _skills_dir = (
            Path(__file__).resolve().parent.parent.parent / "resources" / "skills"
        )
    return _skills_dir


def load_shipped_manifests() -> list[SkillPackManifest]:
    """Load all skill pack manifests from the skills directory."""
    skills_dir = _get_skills_dir()
    if not skills_dir.is_dir():
        return []
    manifests: list[SkillPackManifest] = []
    for path in sorted(skills_dir.glob("*.json")):
        try:
            raw = path.read_text(encoding="utf-8")
            manifest = SkillPackManifest.model_validate_json(raw)
            manifests.append(manifest)
        except (OSError, ValueError) as e:
            logger.debug("load_shipped_manifests: skip %s: %s", path.name, e)
            continue
    return manifests


# AI: Public so the trigger-accuracy benchmark can measure discovery without
# parsing the JSON tool response.
def discover_packs(task_description: str, limit: int = 5) -> list[PackScore]:
    """Return scored pack recommendations for a task, best first.

    # AI: Only packs meeting MIN_RECOMMEND_SCORE are returned. A task matching no
    # pack yields an empty list rather than an arbitrary fallback pack.
    """
    return rank_packs(load_shipped_manifests(), task_description, limit)


def _skill_pack_discover_result(task_description: str | None, limit: int) -> str:
    """Validate and run discover; return JSON string."""
    desc = (task_description or "").strip()
    if not desc:
        return json.dumps(
            error_response(
                error="task_description required when operation is discover",
            ),
            indent=2,
        )
    return _do_discover(desc, limit)


def _skill_pack_load_result(pack_name: str | None) -> str:
    """Validate and run load; return JSON string."""
    name = (pack_name or "").strip()
    if not name:
        return json.dumps(
            error_response(
                error="pack_name required when operation is load",
            ),
            indent=2,
        )
    return _do_load(name)


def _do_discover(task_description: str, limit: int = 5) -> str:
    """Recommend skill packs relevant to a task description. Internal helper."""
    limit = max(1, min(limit, 10))
    recommended = discover_packs(task_description, limit)
    result = success_response(
        task_description=task_description,
        count=len(recommended),
        reason=(
            NO_MATCH_REASON
            if not recommended
            else f"{len(recommended)} pack(s) matched the task description"
        ),
        packs=[
            {
                "name": s.name,
                "description": s.description,
                "score": s.score,
                "reason": describe_match(s),
            }
            for s in recommended
        ],
    )
    return json.dumps(result, indent=2)


def resolve_workflow_inputs(
    phase: SkillWorkflowPhase, ctx: dict[str, object], phase_inputs: Inputs
) -> dict[str, object]:
    """Require each upstream output, even when the caller supplied a fallback."""
    kwargs = dict(phase_inputs.get(phase.name, {}))
    for source, target in phase.inputs.items():
        producer, field = split_source(source)
        values = lookup(ctx, producer)
        if not isinstance(values, dict):
            raise ValueError(f"Missing output object {producer}")
        kwargs[target] = lookup(cast(dict[str, object], values), field)
    if phase.operation is not None:
        kwargs["operation"] = phase.operation
    return kwargs


async def _call_tool(tool: Tool, kwargs: dict[str, object]) -> dict[str, object]:
    raw: object = tool(**kwargs)
    if inspect.isawaitable(raw):
        raw = await raw
    if isinstance(raw, str):
        raw = json.loads(raw)
    if not isinstance(raw, dict):
        raise ValueError("Expected an object from the workflow tool")
    return cast(dict[str, object], raw)


def _passed(phase: SkillWorkflowPhase, raw: dict[str, object]) -> bool:
    status = phase_outcome(raw.get("status"))
    if status is PhaseStatus.RUNNING:
        raise ValueError(f"{phase.tool} is still running")
    passed = status is PhaseStatus.COMPLETED
    if phase.tool == "run_quality_gate":
        preflight = lookup(raw, "preflight_passed")
        if not isinstance(preflight, bool) or (preflight and not passed):
            raise ValueError("Expected consistent Boolean preflight_passed")
        passed = passed and preflight
    if passed and phase.success_condition:
        return evaluate(phase.success_condition, raw)
    return passed


async def _attempt(
    tool: Tool,
    phase: SkillWorkflowPhase,
    ctx: dict[str, object],
    kwargs: dict[str, object],
) -> PhaseResult:
    for iteration in range(1, phase.max_iterations + 1):
        try:
            raw = await _call_tool(tool, kwargs)
            passed = _passed(phase, raw)
            outputs = {
                key: lookup(raw, key) for key in phase.outputs if passed or key in raw
            }
            ctx[phase.name] = {**outputs, "status": lookup(raw, "status")}
            if (
                phase.retry_condition
                and evaluate(phase.retry_condition, ctx)
                and iteration < phase.max_iterations
            ):
                continue
            return PhaseResult(
                name=phase.name, iterations=iteration, passed=passed, outputs=outputs
            )
        except (TypeError, ValueError, OSError, RuntimeError) as exc:
            return PhaseResult(
                name=phase.name,
                iterations=iteration,
                passed=False,
                error=f"{phase.name}: {exc}",
            )
    raise ValueError("Expected at least one workflow iteration")


async def _execute_phase(
    phase: SkillWorkflowPhase,
    tool: Tool,
    ctx: dict[str, object],
    supplied: Inputs,
    blocked: bool,
) -> PhaseResult:
    try:
        if blocked or (phase.condition and not evaluate(phase.condition, ctx)):
            return PhaseResult(
                name=phase.name, iterations=0, passed=not blocked, skipped=True
            )
        kwargs = resolve_workflow_inputs(phase, ctx, supplied)
        return await _attempt(tool, phase, ctx, kwargs)
    except ValueError as exc:
        return PhaseResult(name=phase.name, iterations=0, passed=False, error=str(exc))


def _unavailable(reason: str) -> SkillWorkflowResult:
    return SkillWorkflowResult(passed=False, iterations=0, phases=[], error=reason)


def execute_sequential_workflow(
    manifest: SkillPackManifest,
    handoff_fn: Callable[[str, str, dict[str, object]], None] | None = None,
    phase_inputs: Inputs | None = None,
) -> SkillWorkflowResult:
    """Bind the whole workflow before dispatch. Block downstream work on failure."""
    return asyncio.run(_execute_workflow(manifest, handoff_fn, phase_inputs or {}))


async def _execute_workflow(
    manifest: SkillPackManifest,
    handoff_fn: Callable[[str, str, dict[str, object]], None] | None,
    supplied: Inputs,
) -> SkillWorkflowResult:
    workflow = manifest.workflow
    if workflow is None:
        return _unavailable(f"Skill pack '{manifest.name}' has no workflow block")
    try:
        calls = bind_workflow(workflow, _get_tool_registry(), supplied)
    except ValueError as exc:
        return _unavailable(str(exc))
    ctx: dict[str, object] = {}
    results: list[PhaseResult] = []
    error = None
    for phase in workflow.phases:
        result = await _execute_phase(
            phase, calls[phase.name], ctx, supplied, error is not None
        )
        results.append(result)
        if handoff_fn:
            handoff_fn(manifest.name, phase.name, result.model_dump(mode="json"))
        if not error and (result.error or (phase.required and not result.passed)):
            error = result.error or f"{result.name} failed"
    return SkillWorkflowResult(
        passed=error is None,
        iterations=sum(result.iterations for result in results),
        phases=results,
        error=error,
    )


def _find_manifest(name: str) -> tuple[SkillPackManifest | None, list[str]]:
    """Return (manifest, available_names) for the given pack name."""
    manifests = load_shipped_manifests()
    match = next((m for m in manifests if m.name.lower() == name.lower()), None)
    return match, [m.name for m in manifests]


async def _skill_pack_execute_result(
    pack_name: str | None,
    phase_inputs: dict[str, dict[str, object]] | None = None,
) -> str:
    """Validate and run execute; return JSON string."""
    name = (pack_name or "").strip()
    if not name:
        return json.dumps(
            error_response(error="pack_name required when operation is execute"),
            indent=2,
        )
    manifest, available = _find_manifest(name)
    if manifest is None:
        return json.dumps(
            error_response(
                error=f"Skill pack not found: {pack_name}",
                available=[str(n) for n in available],
            ),
            indent=2,
        )
    result = await _execute_workflow(manifest, None, phase_inputs or {})
    data = result.model_dump(mode="json")
    if not result.passed:
        return json.dumps(error_response(**data), indent=2)
    return json.dumps(success_response(**data), indent=2)


def _do_load(pack_name: str) -> str:
    """Load a skill pack by name. Internal helper."""
    manifests = load_shipped_manifests()
    name_lower = pack_name.strip().lower()
    for m in manifests:
        if m.name.lower() == name_lower:
            return json.dumps(
                success_response(pack=m.model_dump(mode="json")),
                indent=2,
            )
    return json.dumps(
        error_response(
            error=f"Skill pack not found: {pack_name}",
            available=[m.name for m in manifests],
        ),
        indent=2,
    )


# Internalized for tool budget reduction (2026-02-26). Kept as callable for tests and internal use.
@ensure_usage_context
@mcp_tool_wrapper(timeout=MCP_TOOL_TIMEOUT_FAST)
async def skill_pack(
    operation: Literal["discover", "load", "execute"],
    task_description: str | None = None,
    pack_name: str | None = None,
    limit: int = 5,
    phase_inputs: dict[str, dict[str, object]] | None = None,
) -> str:
    """Discover packs by task, load guidance by name, or execute a bound workflow.

    Execution checks every phase before making calls. Unavailable tools,
    operations, inputs and outputs produce an error with zero iterations.
    """
    op = (operation or "").strip().lower()
    if op == "discover":
        return _skill_pack_discover_result(task_description, limit)
    if op == "load":
        return _skill_pack_load_result(pack_name)
    if op == "execute":
        return await _skill_pack_execute_result(pack_name, phase_inputs=phase_inputs)
    return json.dumps(
        error_response(
            error=f"Unknown operation: {operation!r}. Use discover, load, or execute.",
        ),
        indent=2,
    )
