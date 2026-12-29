"""Read the real Do graph and explain priority and eligibility."""

import json
from pathlib import Path

from cortex.core.artifact_graph import ArtifactGraph, PlanNode, compute_artifact_graph
from cortex.core.models import PlanExecutionMode
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.plan_acceptance import acceptance_criteria, uses_plan_acceptance
from cortex.experience.workflow_identity import WorkflowIdentity
from cortex.tools.plans.plan_graph import (
    ordered_do_candidates,
    parse_do_skips,
    waiting_plan_slugs,
)

from .workflow_preview import Finding, PreviewRequest, WorkflowPreview


def _reason(node: PlanNode, skipped: dict[str, str]) -> str:
    reasons: list[str] = []
    if node.execution != PlanExecutionMode.AGENT:
        reasons.append("Operator execution")
    if node.operator_hold:
        reasons.append(f"Operator hold — {node.operator_hold}")
    if node.blocked_by:
        reasons.append("Waiting for " + ", ".join(node.blocked_by))
    if node.acceptance_refusal:
        reasons.append(node.acceptance_refusal)
    if node.slug in skipped:
        reasons.append(f"Excluded for this request — {skipped[node.slug]}")
    if not reasons:
        reasons.append(
            "Missing from eligible roadmap sections"
            if node.can_run_do
            else f"Ineligible status {node.raw_status or 'unknown'}"
        )
    return ". ".join(reasons)


def _acceptance(result: WorkflowPreview, plans: Path, selected: PlanNode) -> None:
    content = (plans / selected.relative_path).read_text(encoding="utf-8")
    if not uses_plan_acceptance(content):
        result.explain(
            "Acceptance",
            "No sealed criteria on this legacy plan",
            selected.relative_path,
            Finding.UNAVAILABLE,
        )
    else:
        for item in acceptance_criteria(content):
            if item.required:
                result.explain(
                    item.criterion_id,
                    f"{item.requirement}. {item.method}. {item.expected}",
                    selected.relative_path,
                    Finding.CONDITIONAL,
                )


def _describe_selected(
    result: WorkflowPreview, plans: Path, selected: PlanNode, *, explicit: bool
) -> None:
    result.selected_plan = selected.slug
    result.scope = f"plan:{selected.slug}"
    reason = (
        "Continue partial work before new plans"
        if selected.has_partial_progress
        else "First eligible plan in roadmap order"
    )
    if explicit:
        reason = "Explicitly selected eligible plan"
    if selected.depends_on:
        reason += ". Completed prerequisites " + ", ".join(selected.depends_on)
    result.explain(selected.slug, reason, "roadmap and dependency graph")
    _acceptance(result, plans, selected)
    result.side_effects_if_executed = [
        "initialize a run",
        "implement and test the plan",
        "record progress after review",
    ]


def explain_selection(
    root: Path,
    result: WorkflowPreview,
    request: PreviewRequest,
    identity: WorkflowIdentity,
) -> None:
    """Share graph eligibility, sticky sorting and request-local exclusions with Do."""
    result.scope = "roadmap"
    plans = get_cortex_path(root, CortexResourceType.PLANS)
    skipped = parse_do_skips(json.dumps(request.skips))
    graph = compute_artifact_graph(plans)
    waiting = waiting_plan_slugs(root, plans, graph)
    ordered = ordered_do_candidates(
        root, plans, graph, skipped, waiting=waiting, explicit=request.plan_slug
    )
    if ordered:
        selected = graph.nodes[ordered[0]]
        _describe_selected(
            result, plans, selected, explicit=request.plan_slug is not None
        )
        location = (plans / selected.relative_path).relative_to(root)
        identity.bind_plan(root, {"scope": result.scope, "plan_file": str(location)})
    else:
        result.explain(
            "Empty selection",
            "No eligible registered agent plan",
            "roadmap and dependency graph",
        )
    _explain_exclusions(result, request, graph, waiting, ordered)


def _explain_exclusions(
    result: WorkflowPreview,
    request: PreviewRequest,
    graph: ArtifactGraph,
    waiting: set[str],
    ordered: list[str],
) -> None:
    for slug in graph.ambiguous_slugs:
        result.explain(
            slug, "Ambiguous plan identity", "plan index", Finding.UNAVAILABLE
        )
    for slug, node in graph.nodes.items():
        if not node.archived and slug not in ordered:
            reason = _reason(node, request.skips)
            if slug in waiting:
                reason = "Waiting for an operator decision"
            elif request.plan_slug and slug != request.plan_slug:
                reason = "Outside the explicit selection"
            result.explain(slug, reason, node.relative_path)
