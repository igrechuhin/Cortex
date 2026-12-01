"""plan(operation=\"graph\") — structured artifact dependency snapshot."""

from __future__ import annotations

from pathlib import Path

from pydantic import Field, TypeAdapter

from cortex.core.artifact_graph import ArtifactGraph, compute_artifact_graph
from cortex.core.constants import MemoryBankFile
from cortex.core.context_logging import MCPContext
from cortex.core.models import PlanStatus
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.usage_context import get_or_resolve_project_root
from cortex.tools.models_base import StrictBaseModel
from cortex.tools.plans.entries_io import read_roadmap_file
from cortex.tools.plans.register_helpers import (
    parse_roadmap_sections,
    registration_plan_path,
    unfenced_roadmap_lines,
)

_DO_SECTIONS = ("blockers", "active_work", "pending", "future")
_DO_SKIPS = TypeAdapter(dict[str, str])


def _empty_str_list() -> list[str]:
    return []


def _empty_cycle_rows() -> list[list[str]]:
    return []


class PlanGraphResult(StrictBaseModel):
    """JSON payload for plan(operation=\"graph\")."""

    status: str = "success"
    ready: list[str] = Field(default_factory=_empty_str_list)
    blocked: dict[str, list[str]] = Field(default_factory=dict)
    operator_holds: dict[str, str] = Field(default_factory=dict)
    acceptance_refusals: dict[str, str] = Field(default_factory=dict)
    do_candidates: list[str] = Field(default_factory=list)
    in_progress: list[str] = Field(default_factory=_empty_str_list)
    done: list[str] = Field(default_factory=_empty_str_list)
    cancelled: list[str] = Field(default_factory=_empty_str_list)
    cycles: list[list[str]] = Field(default_factory=_empty_cycle_rows)
    ambiguous: dict[str, list[str]] = Field(default_factory=dict)
    ascii_dag: str = ""
    message: str | None = None
    error: str | None = None


def _blocked_by_map(graph: ArtifactGraph) -> dict[str, list[str]]:
    detail: dict[str, list[str]] = {}
    for slug in graph.blocked:
        node = graph.nodes.get(slug)
        detail[slug] = list(node.blocked_by) if node is not None else []
    return detail


def _slugs_with_status(
    graph: ArtifactGraph, wanted: PlanStatus, *, active_only: bool
) -> list[str]:
    return sorted(
        slug
        for slug, node in graph.nodes.items()
        if node.status_recognized
        and node.status == wanted
        and node.archive_category is None
        and (wanted == PlanStatus.CANCELLED or node.acceptance_refusal is None)
        and (not active_only or not node.archived)
    )


def render_plan_dependency_edges_ascii(graph: ArtifactGraph, *, max_edges: int) -> str:
    """Render dependent → dependency edges (same order as ``ArtifactGraph.edges``)."""
    if not graph.edges:
        return "(no dependencies)"
    lines: list[str] = []
    for i, (src, dst) in enumerate(graph.edges):
        if i >= max_edges:
            extra = len(graph.edges) - max_edges
            lines.append(f"... ({extra} more edges)")
            break
        lines.append(f"{src} → {dst}")
    return "\n".join(lines)


def build_plan_graph_surface_bundle(
    plans_dir: Path, *, max_ascii_edges: int
) -> dict[str, object] | None:
    """Single graph read for session brief, context resource, and roadmap hints.

    Always resolves dependencies against the archive so a plan whose deps are
    archived ``status: DONE`` reports READY, matching ``plan(operation="graph")``.
    """
    if not plans_dir.is_dir():
        return None
    graph = compute_artifact_graph(plans_dir)
    blocked_detail: dict[str, list[str]] = {}
    for slug in graph.blocked:
        node = graph.nodes.get(slug)
        blocked_detail[slug] = list(node.blocked_by) if node is not None else []
    blocking_edges = sum(len(v) for v in blocked_detail.values())
    summary = (
        f"{len(graph.ready)} plans READY, {len(graph.blocked)} plans BLOCKED "
        f"by {blocking_edges} outstanding dependency link(s)."
    )
    if graph.cycles:
        summary += f" ({len(graph.cycles)} cycle group(s) in scanned plans.)"
    if graph.ambiguous_slugs:
        summary += f" {len(graph.ambiguous_slugs)} ambiguous plan identity slug(s)."
    ascii_edges = render_plan_dependency_edges_ascii(graph, max_edges=max_ascii_edges)
    return {
        "plan_graph_summary": summary,
        "plan_graph_ready": list(graph.ready),
        "plan_graph_blocked": blocked_detail,
        "plan_graph_ambiguous": dict(graph.ambiguous_slugs),
        "plan_graph_ascii_edges": ascii_edges,
    }


def _operator_holds(graph: ArtifactGraph) -> dict[str, str]:
    return {
        slug: hold
        for slug in graph.blocked
        if (hold := graph.nodes[slug].operator_hold)
    }


def _acceptance_refusals(graph: ArtifactGraph) -> dict[str, str]:
    return {
        slug: node.acceptance_refusal
        for slug, node in graph.nodes.items()
        if node.acceptance_refusal
        and (not node.archived or node.status == PlanStatus.DONE)
    }


def _ordered_do_candidates(
    root: Path, plans: Path, graph: ArtifactGraph, skipped: dict[str, str]
) -> list[str]:
    """Apply graph eligibility before roadmap order and sticky partial work."""
    roadmap_path = (
        get_cortex_path(root, CortexResourceType.MEMORY_BANK) / MemoryBankFile.ROADMAP
    )
    roadmap, _ = read_roadmap_file(roadmap_path)
    if roadmap is None:
        return []
    sections = parse_roadmap_sections(roadmap)
    registrations = [
        (index, path)
        for index, line in unfenced_roadmap_lines(roadmap.splitlines())
        if (path := registration_plan_path(line)) is not None
    ]
    eligible = {
        (plans / node.relative_path).relative_to(root).as_posix(): node.slug
        for node in graph.nodes.values()
        if node.can_run_do and node.slug not in skipped
    }
    ordered = dict.fromkeys(
        eligible[path]
        for name in _DO_SECTIONS
        if name in sections
        for index, path in registrations
        if sections[name][0] < index <= sections[name][1] and path in eligible
    )
    return sorted(ordered, key=lambda slug: not graph.nodes[slug].has_partial_progress)


def _parse_do_skips(content: str | None) -> dict[str, str]:
    skipped = _DO_SKIPS.validate_json(content, strict=True) if content else {}
    if any(not reason.strip() for reason in skipped.values()):
        raise ValueError("Every run-local skip requires a reason")
    return skipped


async def plan_graph_json(
    ctx: MCPContext | None, *, include_archive: bool, skip_content: str | None = None
) -> str:
    """Compute ``ArtifactGraph`` and return structured JSON for agents and UIs."""
    try:
        skipped = _parse_do_skips(skip_content)
    except ValueError as exc:
        return PlanGraphResult(status="error", error=str(exc)).model_dump_json()
    root = Path(await get_or_resolve_project_root(ctx))
    plans_dir = get_cortex_path(root, CortexResourceType.PLANS)
    if not plans_dir.is_dir():
        return PlanGraphResult(
            message="Plans directory missing or not a directory",
            ascii_dag="(no plans directory)",
        ).model_dump_json()
    graph = compute_artifact_graph(plans_dir, include_archive=include_archive)
    return PlanGraphResult(
        ready=list(graph.ready),
        blocked=_blocked_by_map(graph),
        operator_holds=_operator_holds(graph),
        acceptance_refusals=_acceptance_refusals(graph),
        do_candidates=_ordered_do_candidates(root, plans_dir, graph, skipped),
        in_progress=_slugs_with_status(graph, PlanStatus.IN_PROGRESS, active_only=True),
        done=_slugs_with_status(graph, PlanStatus.DONE, active_only=False),
        cancelled=_slugs_with_status(graph, PlanStatus.CANCELLED, active_only=False),
        cycles=[list(c) for c in graph.cycles],
        ambiguous=dict(graph.ambiguous_slugs),
        ascii_dag=render_plan_dependency_edges_ascii(graph, max_edges=80),
    ).model_dump_json()
