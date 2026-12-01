"""Artifact-graph checks and plan frontmatter updates during roadmap registration."""

from __future__ import annotations

import re
from codecs import BOM_UTF8
from pathlib import Path
from tempfile import TemporaryDirectory

from cortex.core.artifact_graph import (
    ArtifactGraph,
    PlanNode,
    compute_artifact_graph,
    plan_slug_in_dependency_cycle,
)
from cortex.core.constants import MemoryBankFile
from cortex.core.context_logging import MCPContext, log_client
from cortex.core.exceptions import FileLockTimeoutError
from cortex.core.file_system import FileSystemManager
from cortex.core.models import PlanStatus
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.plan_acceptance import (
    acceptance_error,
    seal_new_acceptance_definitions,
)
from cortex.core.plan_archive_category import reversible_archive_category
from cortex.core.plan_identity import is_reversibly_archived
from cortex.core.plan_metadata import (
    PlanStatusMetadata,
    read_plan_status_metadata,
    resolve_plan_status_token,
)
from cortex.memory.wal import WalOperation
from cortex.tools.plans.completion_transaction_io import hash_text
from cortex.tools.plans.entries_io import write_roadmap_file_locked
from cortex.tools.plans.register_helpers import (
    create_register_error_result,
    replace_live_roadmap_status,
)

_FM_STATUS_RE = re.compile(r"^status\s*:\s*.*$", re.MULTILINE | re.IGNORECASE)


def replace_plan_frontmatter_status(content: str, new_status: PlanStatus) -> str:
    """Set exactly one canonical ``status`` in the first YAML frontmatter block."""
    if not content.removeprefix(BOM_UTF8.decode()).startswith("---"):
        return f"---\nstatus: {new_status.value}\n---\n\n{content}"
    lines = content.splitlines(keepends=True)
    end: int | None = None
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            end = i
            break
    if end is None:
        return content
    frontmatter = lines[1:end]
    tail = "".join(lines[end + 1 :])
    newline = "\r\n" if lines[0].endswith("\r\n") else "\n"
    replacement = f"status: {new_status.value}{newline}"
    updated: list[str] = []
    inserted = False
    for line in frontmatter:
        if _FM_STATUS_RE.match(line):
            if not inserted:
                updated.append(replacement)
                inserted = True
            continue
        updated.append(line)
    if not inserted:
        updated.append(replacement)
    return lines[0] + "".join(updated) + lines[end] + tail


def _format_cycle_detail(slug: str, graph: ArtifactGraph) -> str:
    labels: list[str] = []
    for comp in graph.cycles:
        if slug in comp:
            labels.append(",".join(sorted(comp)))
    return "; ".join(labels) if labels else slug


def _dependency_cycle_error_json(slug: str, graph: ArtifactGraph) -> str:
    detail = _format_cycle_detail(slug, graph)
    msg = (
        f"Cyclic plan dependencies detected involving '{slug}' ({detail}). "
        + "Resolve the cycle before registering."
    )
    return create_register_error_result(msg).model_dump_json()


async def _warn_unknown_depends_on_targets(
    slug: str, depends_on: list[str], graph: ArtifactGraph, ctx: MCPContext | None
) -> None:
    logger_name = "cortex.tools.plans.register"
    for dep in depends_on:
        if dep not in graph.nodes:
            warn_msg = (
                "register_plan_in_roadmap: depends_on entry "
                + repr(dep)
                + " does not match an existing plan file for "
                + repr(slug)
            )
            await log_client(ctx, "warning", warn_msg, logger_name=logger_name)


async def validate_register_artifact_graph_for_plan(
    root: Path,
    plan_path: Path | None,
    ctx: MCPContext | None,
) -> str | None:
    """Reject registration when the plan sits in a dependency cycle; warn on missing deps."""
    if plan_path is None or not plan_path.is_file():
        return None
    plans_dir = get_cortex_path(root, CortexResourceType.PLANS)
    if not plans_dir.is_dir():
        return None
    graph = compute_artifact_graph(plans_dir)
    slug = plan_path.stem
    if slug not in graph.nodes:
        return None
    if plan_slug_in_dependency_cycle(slug, graph):
        return _dependency_cycle_error_json(slug, graph)
    node = graph.nodes[slug]
    await _warn_unknown_depends_on_targets(slug, node.depends_on, graph, ctx)
    return None


def _registration_node(root: Path, plan_path: Path) -> PlanNode | None:
    plans_dir = get_cortex_path(root, CortexResourceType.PLANS)
    node = compute_artifact_graph(plans_dir).nodes.get(plan_path.stem)
    if node is None or node.archived or plans_dir / node.relative_path != plan_path:
        return None
    return node


async def _write_resync_roadmap(
    root: Path, path: Path, before: str, after: str
) -> None:
    if before == after:
        return
    error = await write_roadmap_file_locked(
        path,
        after,
        root,
        wal_operation=WalOperation.WRITE,
        expected_content=before,
        repair_content=False,
    )
    if error:
        raise ValueError(error)


async def _persist_resynced_status(
    root: Path,
    path: Path,
    raw: str,
    target: PlanStatus,
    roadmap_path: Path,
) -> None:
    try:
        roadmap = roadmap_path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        roadmap = ""
    projected = replace_live_roadmap_status(
        roadmap, path.relative_to(root).as_posix(), target
    )
    metadata = read_plan_status_metadata(raw)
    updated = (
        raw
        if metadata.status == target
        else replace_plan_frontmatter_status(raw, target)
    )
    await _write_resync_roadmap(root, roadmap_path, roadmap, projected)
    try:
        await persist_registered_status(root, path, raw, updated)
    except (OSError, ValueError, FileLockTimeoutError) as exc:
        try:
            await _write_resync_roadmap(root, roadmap_path, projected, roadmap)
        except ValueError as rollback_error:
            raise ValueError(f"Roadmap rollback failed: {rollback_error}") from exc
        raise


async def _resync_from_roadmap(
    root: Path,
    plans_dir: Path,
    roadmap_path: Path,
    completed_slug: str | None,
    ctx: MCPContext | None,
) -> int:
    graph = compute_artifact_graph(plans_dir)
    unblocked = 0
    for node in graph.nodes.values():
        if node.archived or not node.status_recognized:
            continue
        if completed_slug is not None and completed_slug not in node.depends_on:
            continue
        if node.status == PlanStatus.IN_PROGRESS and not node.operator_hold:
            continue
        target = node.effective_status
        if target not in {PlanStatus.BLOCKED, PlanStatus.READY}:
            continue
        path = plans_dir / node.relative_path
        try:
            raw = path.read_bytes().decode("utf-8")
            if read_plan_status_metadata(raw).status != node.status:
                continue
            await _persist_resynced_status(root, path, raw, target, roadmap_path)
        except (OSError, ValueError, FileLockTimeoutError) as exc:
            await log_client(ctx, "warning", f"completion resync: {path}: {exc}")
            continue
        if node.status == PlanStatus.BLOCKED and target == PlanStatus.READY:
            unblocked += 1
    return unblocked


async def sync_plan_dependency_statuses_after_completion(
    root: Path,
    ctx: MCPContext | None,
    *,
    completed_slug: str | None = None,
) -> int:
    """Recompute dependency-driven statuses, preserving verified operator holds."""
    plans_dir = get_cortex_path(root, CortexResourceType.PLANS)
    if not plans_dir.is_dir():
        return 0
    roadmap_path = (
        get_cortex_path(root, CortexResourceType.MEMORY_BANK) / MemoryBankFile.ROADMAP
    )
    manager = FileSystemManager(root)
    lock = roadmap_path.with_suffix(".md.lock")
    try:
        await manager.acquire_lock(lock)
    except (OSError, FileLockTimeoutError) as exc:
        await log_client(
            ctx, "warning", f"completion resync: unable to lock roadmap: {exc}"
        )
        return 0
    try:
        return await _resync_from_roadmap(
            root, plans_dir, roadmap_path, completed_slug, ctx
        )
    finally:
        await manager.release_lock(lock)


def _registration_metadata(raw: str) -> PlanStatusMetadata:
    metadata = read_plan_status_metadata(raw)
    if metadata.conflicting:
        raise ValueError(
            "Conflicting plan statuses; resolve metadata before registration"
        )
    if metadata.status == PlanStatus.DONE:
        raise ValueError(
            "Completed plans cannot be registered in roadmap; use activeContext.md"
        )
    if metadata.status == PlanStatus.CANCELLED:
        raise ValueError("Cancelled plans cannot be registered in roadmap")
    return metadata


def _reject_reversible_archive_registration(root: Path, plan: Path | None) -> None:
    if plan is None:
        return
    plans = get_cortex_path(root, CortexResourceType.PLANS)
    if not plan.is_relative_to(plans):
        return
    relative = plan.relative_to(plans).as_posix()
    if reversible_archive_category(relative) is not None or is_reversibly_archived(
        plans, plan.stem
    ):
        raise ValueError("An archived plan must be restored before registration")


def resolve_registration_status(
    root: Path, plan_path: Path | None, requested: str
) -> tuple[str, str | None]:
    """Resolve one effective row/frontmatter status from the original plan read."""
    _reject_reversible_archive_registration(root, plan_path)
    requested_status = resolve_plan_status_token(requested)
    if plan_path is None or not plan_path.is_file():
        if requested_status == PlanStatus.BLOCKED:
            raise ValueError(
                "BLOCKED requires a verified plan hold or unmet dependency"
            )
        return requested, None
    raw = plan_path.read_bytes().decode("utf-8")
    metadata = _registration_metadata(raw)
    refusal = acceptance_error(seal_new_acceptance_definitions(raw))
    if refusal and requested_status in {PlanStatus.READY, PlanStatus.IN_PROGRESS}:
        raise ValueError(refusal)
    node = _registration_node(root, plan_path)
    if node is not None and node.acceptance_refusal != refusal:
        node = node.model_copy(update={"acceptance_refusal": refusal})
    return _resolve_registration_row(requested, metadata, node, refusal), raw


def _resolve_registration_row(
    requested: str,
    metadata: PlanStatusMetadata,
    node: PlanNode | None,
    refusal: str | None,
) -> str:
    requested_status = resolve_plan_status_token(requested)
    effective = node.effective_status if node is not None else PlanStatus.PENDING
    if requested_status == PlanStatus.BLOCKED and effective != PlanStatus.BLOCKED:
        raise ValueError("BLOCKED requires a verified plan hold or unmet dependency")
    if not metadata.recognized and metadata.raw_token is not None:
        return metadata.raw_token
    if (
        node is not None
        and not node.operator_hold
        and refusal is None
        and metadata.status in {PlanStatus.IN_PROGRESS, PlanStatus.READY}
    ):
        effective = metadata.status
    if effective in {PlanStatus.IN_PROGRESS, PlanStatus.READY, PlanStatus.BLOCKED}:
        if requested_status == effective:
            return requested
        return effective.value.replace("_", " ")
    return requested


async def sync_plan_frontmatter_status_after_register(
    root: Path,
    plan_path: Path | None,
    status: str,
    expected_content: str | None,
    ctx: MCPContext | None,
) -> str | None:
    """Persist the already-resolved status atomically, rejecting a stale plan read."""
    if plan_path is None or expected_content is None:
        return None
    metadata = read_plan_status_metadata(expected_content)
    target = resolve_plan_status_token(status)
    if target is None or (not metadata.recognized and metadata.raw_token is not None):
        updated = expected_content
    elif metadata.recognized and metadata.status == target:
        updated = expected_content
    else:
        updated = replace_plan_frontmatter_status(expected_content, target)
    updated = seal_new_acceptance_definitions(updated)
    try:
        await persist_registered_status(root, plan_path, expected_content, updated)
        return None
    except Exception as exc:
        message = f"Could not update plan status in {plan_path}: {exc}"
        await log_client(ctx, "error", message, logger_name=__name__)
        return message


async def persist_registered_status(
    root: Path, plan_path: Path, before: str, updated: str
) -> None:
    if read_plan_status_metadata(updated).status in {
        PlanStatus.READY,
        PlanStatus.IN_PROGRESS,
    }:
        if error := acceptance_error(updated):
            raise ValueError(error)
    manager = FileSystemManager(root)
    lock = plan_path.with_suffix(plan_path.suffix + ".lock")
    await manager.acquire_lock(lock)
    try:
        if not plan_path.is_file() or hash_text(
            plan_path.read_bytes().decode("utf-8")
        ) != hash_text(before):
            raise ValueError("Plan content changed since registration preparation")
        if updated == before:
            return
        with TemporaryDirectory(dir=plan_path.parent) as staging:
            staged = Path(staging) / plan_path.name
            _ = staged.write_text(updated, encoding="utf-8")
            staged.chmod(plan_path.stat().st_mode)
            _ = staged.replace(plan_path)
    finally:
        await manager.release_lock(lock)
