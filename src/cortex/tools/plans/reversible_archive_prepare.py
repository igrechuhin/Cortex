"""Prepare exact plan, roadmap and history changes for a reversible archive."""

from pathlib import Path

from pydantic import Field

from cortex.core.artifact_graph import compute_artifact_graph
from cortex.core.canonical_project import sha256_bytes
from cortex.core.constants import MemoryBankFile
from cortex.core.models import PlanStatus
from cortex.core.operator_plan_holds import read_operator_plan_holds
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.plan_acceptance import acceptance_error
from cortex.core.plan_archive_category import ReversibleArchiveCategory
from cortex.core.plan_identity import build_plan_identity_index
from cortex.core.plan_metadata import read_frontmatter_fields, read_plan_status_metadata
from cortex.tools.files.artifact_migration_links import rewrite_links
from cortex.tools.models_base import StrictBaseModel
from cortex.tools.plans.cancellation_prepare import (
    replace_plan_status_scalar,
    rewrite_moved_plan_roadmap_links,
)
from cortex.tools.plans.completion_transaction_io import (
    read_required_text,
    utc_now_iso,
    validate_contained_path,
)
from cortex.tools.plans.completion_transaction_models import (
    CompletionFileKey,
    PreparedCompletionFile,
    ReversibleArchiveAction,
    ReversibleArchiveRequest,
)
from cortex.tools.plans.entries_content import remove_line_at
from cortex.tools.plans.register_helpers import (
    find_insertion_line_for_section,
    find_live_plan_registration_line,
    parse_roadmap_sections,
    replace_live_roadmap_status,
)
from cortex.tools.plans.reversible_archive_paths import (
    reversible_archive_paths,
    reversible_move_paths,
)

_ACTIVE_STATUSES = frozenset(
    {PlanStatus.PENDING, PlanStatus.READY, PlanStatus.BLOCKED, PlanStatus.IN_PROGRESS}
)


class ArchiveHistoryEvent(StrictBaseModel):
    """Durable source and operator decision for an archive or restore."""

    request: ReversibleArchiveRequest
    timestamp: str
    result_sha256: str
    original_status: PlanStatus
    roadmap_entry: str
    roadmap_section: str
    original_plan: str | None = None


class ArchiveHistory(StrictBaseModel):
    """Ordered lifecycle decision history for a single plan identity."""

    records: list[ArchiveHistoryEvent] = Field(min_length=1)


class ArchivePreimages(StrictBaseModel):
    """Validated current documents needed to prepare one move."""

    root: Path
    active: Path
    source: Path
    destination: Path
    history_path: Path
    roadmap_path: Path
    plan: str
    roadmap: str


class PreparedReversibleArchive(StrictBaseModel):
    """Fully validated move and exact input and output contents."""

    paths: ArchivePreimages
    files: list[PreparedCompletionFile]
    status: PlanStatus
    roadmap_line_removed: int | None = None


def read_archive_preimages(
    root: Path,
    name: str,
    category: ReversibleArchiveCategory,
    action: ReversibleArchiveAction,
) -> ArchivePreimages:
    """Resolve unique input paths without writing, including on preview."""
    active, archived, history = reversible_archive_paths(root, name, category)
    source, destination = reversible_move_paths(root, name, category, action)
    roadmap = (
        get_cortex_path(root, CortexResourceType.MEMORY_BANK) / MemoryBankFile.ROADMAP
    )
    for path in (active, archived, history, roadmap):
        validate_contained_path(path, root)
    if destination.exists():
        raise FileExistsError(f"Plan destination already exists: {destination}")
    _verify_unique_source(active.parent, source)
    return ArchivePreimages(
        root=root,
        active=active,
        source=source,
        destination=destination,
        history_path=history,
        roadmap_path=roadmap,
        plan=read_required_text(source, root, exact=True),
        roadmap=read_required_text(roadmap, root, exact=True),
    )


def _verify_unique_source(plans: Path, source: Path) -> None:
    if any(
        candidate != source
        for candidate in plans.rglob("*.md")
        if candidate.name.casefold() == source.name.casefold()
    ):
        raise ValueError(f"Ambiguous plan identity: multiple paths for {source.stem}")
    row = build_plan_identity_index(plans).unique.get(source.stem)
    if row is None or row.path != source:
        raise ValueError("Source must be the unique expected plan document")


def read_archive_history(content: str) -> ArchiveHistory:
    """Parse durable lifecycle evidence without treating it as approval."""
    return ArchiveHistory.model_validate_json(content)


def _read_history(
    paths: ArchivePreimages,
) -> tuple[str | None, list[ArchiveHistoryEvent]]:
    if not paths.history_path.exists():
        return None, []
    raw = read_required_text(paths.history_path, paths.root, exact=True)
    history = read_archive_history(raw)
    if any(
        record.request.plan_file_name != paths.active.name for record in history.records
    ):
        raise ValueError("Archive history does not match the plan identity")
    return raw, history.records


def _plan_status(plan: str) -> PlanStatus:
    metadata = read_plan_status_metadata(plan)
    if (
        len(read_frontmatter_fields(plan, "status")) != 1
        or not metadata.recognized
        or metadata.status not in _ACTIVE_STATUSES
    ):
        raise ValueError("The plan must have one recognized active frontmatter status")
    return metadata.status


def _move_plan_links(paths: ArchivePreimages) -> str:
    return rewrite_links(
        paths.plan.encode(),
        paths.source,
        paths.destination,
        {paths.source: paths.destination},
        paths.root,
    ).decode()


def _move_roadmap_links(paths: ArchivePreimages, roadmap: str) -> str:
    return rewrite_moved_plan_roadmap_links(
        roadmap, paths.roadmap_path, paths.source, paths.destination, paths.root
    )


def _make_event(
    request: ReversibleArchiveRequest,
    plan: str,
    status: PlanStatus,
    entry: str,
    section: str,
    original_plan: str | None = None,
) -> ArchiveHistoryEvent:
    return ArchiveHistoryEvent(
        request=request,
        timestamp=utc_now_iso(),
        result_sha256=sha256_bytes(plan.encode()),
        original_status=status,
        roadmap_entry=entry,
        roadmap_section=section,
        original_plan=original_plan,
    )


def _registration_section(roadmap: str, line: int) -> str:
    sections = parse_roadmap_sections(roadmap.replace("\r\n", "\n"))
    return next(
        (key for key, bounds in sections.items() if bounds[0] < line - 1 <= bounds[1]),
        "pending",
    )


def _archive_changes(
    paths: ArchivePreimages,
    request: ReversibleArchiveRequest,
    history: list[ArchiveHistoryEvent],
) -> tuple[str, str, ArchiveHistoryEvent, int | None]:
    if history and history[-1].request.action == ReversibleArchiveAction.ARCHIVE:
        raise ValueError("Archive history already records this plan as archived")
    status = _plan_status(paths.plan)
    identity = paths.source.relative_to(paths.root).as_posix()
    line = find_live_plan_registration_line(paths.roadmap, identity)
    if line is None:
        raise ValueError("The active plan needs one canonical roadmap registration")
    section = _registration_section(paths.roadmap, line)
    entry = paths.roadmap.splitlines()[line - 1]
    plan = _move_plan_links(paths)
    roadmap = _move_roadmap_links(paths, remove_line_at(paths.roadmap, line))
    original = paths.plan if plan != paths.plan else None
    return (
        plan,
        roadmap,
        _make_event(request, plan, status, entry, section, original),
        line,
    )


def _restore_status(
    paths: ArchivePreimages, original: PlanStatus, restored_plan: str
) -> PlanStatus:
    archive_node = compute_artifact_graph(paths.active.parent).nodes[paths.active.stem]
    active = archive_node.model_copy(
        update={
            "archived": False,
            "archive_category": None,
            "status": original,
            "acceptance_refusal": acceptance_error(restored_plan),
            "operator_hold": read_operator_plan_holds().get(str(paths.active)),
        }
    )
    return active.effective_status


def _restore_plan(
    paths: ArchivePreimages, event: ArchiveHistoryEvent, status: PlanStatus
) -> str:
    original = event.original_plan
    if sha256_bytes(paths.plan.encode()) != event.result_sha256:
        plan = _move_plan_links(paths)
    else:
        plan = original if original is not None else paths.plan
    current = read_plan_status_metadata(plan)
    if (
        current.recognized
        and current.status == status
        and len(read_frontmatter_fields(plan, "status")) == 1
    ):
        return plan
    updated = replace_plan_status_scalar(plan.encode(), status).decode()
    if _plan_status(updated) != status:
        raise ValueError("Restore did not produce the expected active plan status")
    return updated


def _restore_roadmap(
    paths: ArchivePreimages, event: ArchiveHistoryEvent, status: PlanStatus
) -> str:
    active = paths.active.relative_to(paths.root).as_posix()
    archived = paths.source.relative_to(paths.root).as_posix()
    for identity in (active, archived):
        if find_live_plan_registration_line(paths.roadmap, identity) is not None:
            raise ValueError(
                "The roadmap already has a live registration for this plan"
            )
    roadmap = _move_roadmap_links(paths, paths.roadmap)
    if find_live_plan_registration_line(event.roadmap_entry, active) != 1:
        raise ValueError("Archive history registration does not match the plan")
    after = _insert_restored_registration(roadmap, event)
    return replace_live_roadmap_status(after, active, status)


def _insert_restored_registration(roadmap: str, event: ArchiveHistoryEvent) -> str:
    normalized = roadmap.replace("\r\n", "\n")
    sections = parse_roadmap_sections(normalized)
    bounds = sections.get(event.roadmap_section) or sections.get("pending")
    if bounds is None:
        raise ValueError(
            "The roadmap has no section for restoring the plan registration"
        )
    line = find_insertion_line_for_section(normalized.split("\n"), *bounds)
    raw_lines = roadmap.splitlines(keepends=True)
    ending = "\r\n" if "\r\n" in roadmap else "\n"
    if (
        line == len(raw_lines)
        and raw_lines
        and not raw_lines[-1].endswith(("\n", "\r"))
    ):
        raw_lines[-1] += ending
    raw_lines.insert(line, event.roadmap_entry + ending)
    return "".join(raw_lines)


def _restore_changes(
    paths: ArchivePreimages,
    request: ReversibleArchiveRequest,
    history: list[ArchiveHistoryEvent],
) -> tuple[str, str, ArchiveHistoryEvent, int | None]:
    if not history:
        raise ValueError("Restore requires the original archive history")
    event = history[-1]
    if (
        event.request.action != ReversibleArchiveAction.ARCHIVE
        or event.request.category != request.category
        or event.original_status not in _ACTIVE_STATUSES
    ):
        raise ValueError("Restore does not match the current archived plan history")
    original_plan = _restore_plan(paths, event, event.original_status)
    status = _restore_status(paths, event.original_status, original_plan)
    plan = _restore_plan(paths, event, status)
    roadmap = _restore_roadmap(paths, event, status)
    restored = _make_event(
        request, plan, status, event.roadmap_entry, event.roadmap_section
    )
    return plan, roadmap, restored, None


def _archive_files(
    paths: ArchivePreimages,
    plan: str,
    roadmap: str,
    history_before: str | None,
    history: list[ArchiveHistoryEvent],
) -> list[PreparedCompletionFile]:
    return [
        PreparedCompletionFile(
            key=CompletionFileKey.PLAN, path=paths.source, before=paths.plan, after=plan
        ),
        PreparedCompletionFile(
            key=CompletionFileKey.ROADMAP,
            path=paths.roadmap_path,
            before=paths.roadmap,
            after=roadmap,
        ),
        PreparedCompletionFile(
            key=CompletionFileKey.ARCHIVE_HISTORY,
            path=paths.history_path,
            before=history_before or "",
            before_exists=history_before is not None,
            after=ArchiveHistory(records=history).model_dump_json(indent=2) + "\n",
        ),
    ]


def _validate_archive_inputs(
    paths: ArchivePreimages, request: ReversibleArchiveRequest
) -> tuple[str | None, list[ArchiveHistoryEvent]]:
    if sha256_bytes(paths.plan.encode()) != request.expected_sha256:
        raise ValueError("Stale expected_sha256: plan bytes changed; read again")
    if sha256_bytes(paths.roadmap.encode()) != request.expected_roadmap_sha256:
        raise ValueError(
            "Stale expected_roadmap_sha256: roadmap bytes changed; preview again"
        )
    before, history = _read_history(paths)
    history_digest = sha256_bytes(before.encode()) if before is not None else None
    if history_digest != request.expected_history_sha256:
        raise ValueError(
            "Stale expected_history_sha256: archive history changed; preview again"
        )
    if any(event.request.approval_id == request.approval_id for event in history):
        raise ValueError("This archive approval has already been used")
    return before, history


def prepare_reversible_archive(
    root: Path, request: ReversibleArchiveRequest
) -> PreparedReversibleArchive:
    """Prepare one history-bound move; no target mutations occur here."""
    paths = read_archive_preimages(
        root, request.plan_file_name, request.category, request.action
    )
    before, history = _validate_archive_inputs(paths, request)
    changes = (
        _archive_changes
        if request.action == ReversibleArchiveAction.ARCHIVE
        else _restore_changes
    )
    plan, roadmap, event, line = changes(paths, request, history)
    return PreparedReversibleArchive(
        paths=paths,
        files=_archive_files(paths, plan, roadmap, before, [*history, event]),
        status=event.original_status,
        roadmap_line_removed=line,
    )
