"""
Plan CRUD: create_plan, list_plans, get_plan.

Implementation module for plan file creation, listing, and reading.
"""

from pathlib import Path
from typing import Literal

from cortex.core.canonical_project import parse_read_source
from cortex.core.constants import MCP_TOOL_TIMEOUT_MEDIUM
from cortex.core.context_logging import MCPContext, log_client
from cortex.core.mcp_stability import ensure_usage_context, mcp_tool_wrapper
from cortex.core.models import PlanningMode, PlanReadSource
from cortex.core.plan_acceptance import initialize_plan_acceptance
from cortex.core.plan_change_history import ensure_change_history_section
from cortex.core.plan_utils import (
    apply_clarifications_summary_to_plan,
    apply_independence_parallel_markers,
)
from cortex.core.project_root_resolver import resolve_project_root_async
from cortex.tools.models_base import StrictBaseModel
from cortex.tools.plans.canonical_reads import (
    canonical_get_plan,
    canonical_list_plans,
)
from cortex.tools.plans.constitutional_scan import apply_constitutional_compliance
from cortex.tools.plans.crud_helpers import (
    create_error_result,
    create_plan_file,
    create_success_result,
    get_plan_impl,
    list_plans_impl,
)
from cortex.tools.plans.crud_models import (
    CreatePlanResult,
    GetPlanResult,
    ListPlansResult,
    PlanEntry,
)
from cortex.tools.plans.plan_log_paths import (
    PlanLogPathError,
    inject_decision_basis_from_explore_log,
    inject_shaping_constraints_from_shape_log,
)
from cortex.tools.plans.terminology_gate import check_plan_terminology
from cortex.wiki.glossary_models import TerminologyReport

__all__ = [
    "build_staged_plan_markdown",
    "create_plan",
    "list_plans",
    "get_plan",
    "CreatePlanResult",
    "ListPlansResult",
    "GetPlanResult",
    "PlanEntry",
]


async def _handle_plan_result(
    plan_path: Path | None,
    error: str | None,
    ctx: MCPContext | None,
    terminology: TerminologyReport | None = None,
) -> str:
    """Handle plan creation result."""
    if error:
        await log_client(
            ctx,
            "warning",
            f"create_plan: {error}",
            logger_name=__name__,
        )
        return create_error_result(error).model_dump_json()

    await log_client(
        ctx,
        "info",
        f"create_plan: success - {plan_path}",
        logger_name=__name__,
    )
    return create_success_result(plan_path, terminology=terminology).model_dump_json()


async def _log_terminology_findings(
    ctx: MCPContext | None, terminology: TerminologyReport
) -> None:
    """Report glossary collisions as info — advisory, never an error."""
    if not terminology.checked or not terminology.findings:
        return
    await log_client(
        ctx,
        "info",
        (
            f"create_plan: {len(terminology.findings)} advisory terminology "
            f"finding(s) — {terminology.summary()}"
        ),
        logger_name=__name__,
    )


def _prepare_plan_markdown_for_create(
    project_root: Path, content: str
) -> tuple[str, int]:
    """Run constitution compliance scan and clarification summary insertion."""
    md, _ = apply_constitutional_compliance(project_root, content)
    return apply_clarifications_summary_to_plan(md)


async def _log_clarification_marker_count(
    ctx: MCPContext | None, n_markers: int
) -> None:
    if not n_markers:
        return
    await log_client(
        ctx,
        "info",
        (
            f"create_plan: plan contains {n_markers} NEEDS CLARIFICATION marker(s); "
            "## Clarifications Needed section inserted."
        ),
        logger_name=__name__,
    )


class PlanCreateInputs(StrictBaseModel):
    """Caller-supplied inputs for plan creation, shared by both planning modes."""

    title: str
    content: str
    slug: str | None = None
    explore_log_path: str | None = None
    shape_log_path: str | None = None


def build_staged_plan_markdown(
    root: Path,
    content: str,
    explore_log_path: str | None,
    shape_log_path: str | None = None,
) -> tuple[str, int]:
    """Run the standard plan(create) markdown pipeline before writing a file.

    Raises:
        PlanLogPathError: If either log path escapes the project root.
    """
    # AI: Single entrypoint so step-mode and fast-forward create share identical prep.
    final_content, n_clarifications = _prepare_plan_markdown_for_create(root, content)
    final_content = ensure_change_history_section(final_content)
    final_content = inject_decision_basis_from_explore_log(
        project_root=root,
        plan_content=final_content,
        explore_log_path=explore_log_path,
    )
    # AI: Shaping constraints are prepended last so they sit above Decision Basis —
    # resolved requirements outrank the approach chosen while exploring.
    final_content = inject_shaping_constraints_from_shape_log(
        project_root=root,
        plan_content=final_content,
        shape_log_path=shape_log_path,
    )
    final_content = apply_independence_parallel_markers(final_content)
    return final_content, n_clarifications


async def _create_step_mode_branch(
    inputs: PlanCreateInputs,
    ctx: MCPContext | None,
) -> str:
    from cortex.tools.plans.step_plan_workflow import create_step_draft_plan

    plan_path, error, review_prompt = await create_step_draft_plan(inputs, ctx)
    if error:
        return await _handle_plan_result(plan_path, error, ctx)
    await log_client(
        ctx,
        "info",
        "create_plan: step-by-step draft created",
        logger_name=__name__,
    )
    return create_success_result(
        plan_path,
        planning_mode=PlanningMode.STEP_BY_STEP.value,
        review_prompt=review_prompt,
    ).model_dump_json()


async def _create_fast_forward_branch(
    inputs: PlanCreateInputs,
    ctx: MCPContext | None,
) -> str:
    root = await resolve_project_root_async(None, ctx)
    final_content, n_clarifications = build_staged_plan_markdown(
        root, inputs.content, inputs.explore_log_path, inputs.shape_log_path
    )
    await _log_clarification_marker_count(ctx, n_clarifications)
    try:
        final_content = initialize_plan_acceptance(final_content)
    except ValueError as exc:
        return await _handle_plan_result(None, str(exc), ctx)
    plan_path, error = create_plan_file(root, inputs.title, inputs.slug, final_content)
    # AI: Terminology check runs after the file is written so a collision can never
    # prevent the plan from existing — the gate is advisory by design.
    terminology = check_plan_terminology(root, final_content)
    await _log_terminology_findings(ctx, terminology)
    return await _handle_plan_result(plan_path, error, ctx, terminology)


async def _create_plan_impl(
    inputs: PlanCreateInputs,
    ctx: MCPContext | None,
    planning_mode: PlanningMode = PlanningMode.FAST_FORWARD,
) -> str:
    """Implementation of create_plan logic."""
    await log_client(ctx, "info", "create_plan: starting", logger_name=__name__)

    try:
        if planning_mode == PlanningMode.STEP_BY_STEP:
            return await _create_step_mode_branch(inputs, ctx)
        return await _create_fast_forward_branch(inputs, ctx)
    except PlanLogPathError as e:
        await log_client(ctx, "error", f"create_plan: {e}", logger_name=__name__)
        return CreatePlanResult(
            status="error",
            file_path=None,
            message=str(e),
            error="Invalid plan log path",
        ).model_dump_json()
    except Exception as e:
        await log_client(ctx, "error", f"create_plan: {e}", logger_name=__name__)
        return CreatePlanResult(
            status="error",
            file_path=None,
            message="Unexpected error",
            error=str(e),
        ).model_dump_json()


@ensure_usage_context
@mcp_tool_wrapper(timeout=MCP_TOOL_TIMEOUT_MEDIUM)
async def create_plan(
    operation: Literal["create", "list", "get"] = "create",
    title: str | None = None,
    content: str | None = None,
    slug: str | None = None,
    explore_log_path: str | None = None,
    shape_log_path: str | None = None,
    include_archive: bool = False,
    response_format: str = "content",
    planning_mode: str | None = None,
    source: str = "local",
    ctx: MCPContext | None = None,
) -> str:
    """Create, list, or get plan files (single tool for plan CRUD).

    USE WHEN: Creating a plan (operation=create), listing plans (operation=list),
    or reading a plan by slug (operation=get).

    EXAMPLES:
    - create_plan(operation="create", title="Phase 60", content="# Plan...")
    - create_plan(operation="list") or create_plan(operation="list", include_archive=True)
    - create_plan(operation="get", slug="phase-58-multi-agent")
    - create_plan(operation="get", slug="phase-58", source="canonical")

    RETURNS: JSON (CreatePlanResult, ListPlansResult, or GetPlanResult per operation).

    Parameters:
    - operation: 'create' (default), 'list', or 'get'
    - title: Plan title (required when operation=create)
    - content: Full markdown content (required when operation=create)
    - slug: Filename without .md (optional for create; required when operation=get)
    - explore_log_path: Project-relative explore decision log (adds `## Decision Basis`)
    - shape_log_path: Project-relative shaping record (adds `## Shaping Constraints`)
    - include_archive: Include archive plans when operation=list (default False)
    - response_format: 'content' or 'metadata' when operation=get (default 'content')
    - source: 'local' (default) or 'canonical' for list/get — reads the
      git-verified canonical main worktree with a provenance block
    """
    parsed_source = parse_read_source(source)
    if parsed_source is None:
        return _invalid_source_result(source)
    if parsed_source is PlanReadSource.CANONICAL:
        return await _canonical_plan_read(
            operation, slug, response_format, include_archive, ctx
        )
    if operation == "list":
        return await _list_plans_tool_impl(include_archive, ctx)
    if operation == "get":
        return await _handle_get_plan(slug, response_format, ctx)
    return await _handle_create_plan(
        title, content, slug, explore_log_path, shape_log_path, planning_mode, ctx
    )


def _invalid_source_result(source: str) -> str:
    return CreatePlanResult(
        status="error",
        file_path=None,
        message=f"Invalid source '{source}'. Use 'local' (default) or 'canonical'.",
        error="Invalid source",
    ).model_dump_json()


async def _canonical_plan_read(
    operation: str,
    slug: str | None,
    response_format: str,
    include_archive: bool,
    ctx: MCPContext | None,
) -> str:
    """Dispatch canonical list/get reads; every other operation fails closed."""
    if operation not in ("list", "get"):
        return CreatePlanResult(
            status="error",
            file_path=None,
            message=(
                "source='canonical' only supports read operations 'list' "
                "and 'get'; create reads and writes the local root."
            ),
            error="Canonical source is read-only",
        ).model_dump_json()
    root = await resolve_project_root_async(None, ctx)
    if operation == "list":
        return canonical_list_plans(root, include_archive)
    return await _canonical_get(slug, response_format, root)


async def _canonical_get(slug: str | None, response_format: str, root: Path) -> str:
    if not slug:
        return GetPlanResult(
            status="error",
            slug=None,
            content=None,
            title=None,
            plan_status=None,
            relative_path=None,
            message="slug is required when operation is 'get'",
            error="Missing slug",
        ).model_dump_json()
    return canonical_get_plan(root, slug, response_format)


async def _handle_create_plan(
    title: str | None,
    content: str | None,
    slug: str | None,
    explore_log_path: str | None,
    shape_log_path: str | None,
    planning_mode: str | None,
    ctx: MCPContext | None,
) -> str:
    """Validate create-specific arguments, then run the create pipeline."""
    if not title or not content:
        return CreatePlanResult(
            status="error",
            file_path=None,
            message="title and content are required when operation is 'create'",
            error="Missing title or content",
        ).model_dump_json()
    from cortex.tools.plans.step_plan_workflow import planning_mode_from_param

    mode_enum = planning_mode_from_param(planning_mode)
    inputs = PlanCreateInputs(
        title=title,
        content=content,
        slug=slug,
        explore_log_path=explore_log_path,
        shape_log_path=shape_log_path,
    )
    return await _create_plan_impl(inputs, ctx, mode_enum)


async def _handle_get_plan(
    slug: str | None, response_format: str, ctx: MCPContext | None
) -> str:
    if not slug:
        return GetPlanResult(
            status="error",
            slug=None,
            content=None,
            title=None,
            plan_status=None,
            relative_path=None,
            message="slug is required when operation is 'get'",
            error="Missing slug",
        ).model_dump_json()
    return await _get_plan_tool_impl(slug, response_format, ctx)


async def _list_plans_tool_impl(include_archive: bool, ctx: MCPContext | None) -> str:
    """Implementation of list_plans tool."""
    await log_client(ctx, "info", "list_plans: starting", logger_name=__name__)
    try:
        root = await resolve_project_root_async(None, ctx)
        result = list_plans_impl(root, include_archive)
        return result.model_dump_json()
    except Exception as e:
        await log_client(ctx, "error", f"list_plans: {e}", logger_name=__name__)
        return ListPlansResult(
            status="error",
            plans=[],
            message="Unexpected error",
            error=str(e),
        ).model_dump_json()


async def list_plans(
    include_archive: bool = False,
    ctx: MCPContext | None = None,
) -> str:
    """List plan files in the plans directory (internal / tests; not MCP-registered).

    Deprecated for agents: use ``plan(operation='list')`` (or ``create_plan`` with
    ``operation='list'``) instead. This callable remains for programmatic callers.

    USE WHEN: Checking for existing plans before creating a new one (e.g. Plan prompt
    Step 2.5) or discovering plan slugs for get_plan.

    EXAMPLES: 'list plans', 'list plans include_archive=true', 'what plans exist'.

    RETURNS: JSON with status, plans (list of {slug, title}), and error if any.

    Args:
        include_archive: If True, include plans under .cortex/plans/archive/.
            Default: False.

    Example:
        >>> list_plans()
        {"status": OperationStatus.SUCCESS.value, "plans": [{"slug": "phase-58-multi-agent", "title": "Phase 58..."}], "count": 5}
    """
    return await _list_plans_tool_impl(include_archive, ctx)


async def _get_plan_tool_impl(
    slug: str, response_format: str, ctx: MCPContext | None
) -> str:
    """Implementation of get_plan tool."""
    await log_client(ctx, "info", "get_plan: starting", logger_name=__name__)
    try:
        root = await resolve_project_root_async(None, ctx)
        result = get_plan_impl(root, slug, response_format)
        return result.model_dump_json()
    except Exception as e:
        await log_client(ctx, "error", f"get_plan: {e}", logger_name=__name__)
        return GetPlanResult(
            status="error",
            slug=slug,
            content=None,
            title=None,
            plan_status=None,
            relative_path=None,
            message="Unexpected error",
            error=str(e),
        ).model_dump_json()


async def get_plan(
    slug: str,
    response_format: str = "content",
    ctx: MCPContext | None = None,
) -> str:
    """Read a plan by slug (internal / tests; not MCP-registered).

    Deprecated for agents: use ``plan(operation='get', slug=...)`` instead. This
    callable remains for programmatic callers.

    USE WHEN: Enriching an existing plan or checking plan content without raw file reads.

    EXAMPLES: 'get_plan(slug="phase-58-multi-agent")', 'get plan phase-9-excellence',
    'get_plan(slug="plan-foo", response_format="metadata")'.

    RETURNS: JSON with status, slug, and either content (full text) or title/plan_status (metadata).

    Args:
        slug: Plan filename without .md (e.g. phase-60-feature or plan-anthropic-context-engineering-alignment).
        response_format: "content" (default) for full markdown; "metadata" for title and status only.

    Example:
        >>> get_plan(slug="phase-58-multi-agent", response_format="metadata")
        {"status": OperationStatus.SUCCESS.value, "slug": "phase-58-multi-agent", "title": "Phase 58...", "plan_status": "PENDING", "message": "..."}
    """
    return await _get_plan_tool_impl(slug, response_format, ctx)
