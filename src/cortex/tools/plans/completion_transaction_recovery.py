"""Conflict-aware rollback and replay checks for plan completion."""

from __future__ import annotations

from pathlib import Path

from cortex.core.constants import MemoryBankFile
from cortex.core.exceptions import (
    FileConflictError,
    FileLockTimeoutError,
    GitConflictError,
)
from cortex.core.file_system import FileSystemManager
from cortex.core.models import PlanStatus
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.plan_acceptance import acceptance_error
from cortex.tools.plans.archive_links import relocated_markdown
from cortex.tools.plans.completion_content import find_roadmap_bullet_line
from cortex.tools.plans.completion_io import (
    remove_owned_exact_text,
    write_owned_exact_text,
    write_owned_reference,
)
from cortex.tools.plans.completion_transaction_io import (
    hash_text,
    read_payload,
    read_required_text,
    read_transaction_text,
    resolve_archive_paths,
    resolve_record_file,
    save_record_phase,
    write_owned_text,
)
from cortex.tools.plans.completion_transaction_models import (
    CancellationRequest,
    CompletedArchiveRequest,
    CompletionFileKey,
    CompletionFileRecord,
    CompletionOperationRecord,
    CompletionPhase,
    CompletionRequest,
    ReversibleArchiveRequest,
    uses_exact_transaction_bytes,
)
from cortex.tools.plans.completion_validation import require_linked_plan_completion
from cortex.tools.plans.register_artifact_graph import replace_plan_frontmatter_status
from cortex.tools.plans.register_helpers import find_live_plan_registration_line


def _restore_archive(project_root: Path, record: CompletionOperationRecord) -> None:
    resolved = resolve_archive_paths(project_root, record)
    if resolved is None:
        return
    source, destination = resolved
    if not destination.exists():
        return
    plan_state = next(
        item for item in record.files if item.key == CompletionFileKey.PLAN
    )
    if uses_exact_transaction_bytes(record.request):
        _restore_exact_archive(source, destination, plan_state)
        return
    if source.exists():
        raise ValueError("Recovery conflict: plan exists in source and archive")
    if hash_text(destination.read_text(encoding="utf-8")) != plan_state.after_hash:
        raise ValueError("Recovery conflict: archived plan changed")
    _ = destination.replace(source)


def _restore_exact_archive(
    source: Path, destination: Path, plan_state: CompletionFileRecord
) -> None:
    archive_hash = None
    if destination.is_file():
        archive_hash = hash_text(read_transaction_text(destination, True))
    if archive_hash != plan_state.after_hash:
        if source.is_file() and hash_text(read_transaction_text(source, True)) in {
            plan_state.before_hash,
            plan_state.after_hash,
        }:
            # AI: The exclusive move left this competing destination untouched.
            return
        raise ValueError("Recovery conflict: archived plan changed")
    if source.exists():
        if not source.samefile(destination):
            raise ValueError("Recovery conflict: plan exists in source and archive")
    else:
        source.hardlink_to(destination)
    destination.unlink()


async def _restore_files(
    project_root: Path,
    operations_root: Path,
    manager: FileSystemManager,
    record: CompletionOperationRecord,
) -> None:
    conflicts: list[str] = []
    for item in reversed(record.files):
        reference = item.key == CompletionFileKey.REFERENCE
        exact = reference or uses_exact_transaction_bytes(record.request)
        writer = write_owned_exact_text if exact else write_owned_text
        if reference:
            writer = write_owned_reference
        target = resolve_record_file(project_root, item)
        before = read_payload(operations_root, item.before_payload)
        if not item.before_exists:
            if target.exists():
                await remove_owned_exact_text(manager, target, item.after_hash)
            continue
        current_hash = hash_text(read_transaction_text(target, exact))
        if current_hash == item.before_hash:
            continue
        if current_hash != item.after_hash:
            # AI: One concurrent edit must not strand the other links or
            # completion entries pointing at a destination we just rolled back.
            conflicts.append(str(target))
            continue
        await writer(manager, target, before, item.after_hash, True)
    if conflicts:
        raise ValueError(f"Recovery conflict: unrelated edit detected in {conflicts}")


async def rollback_completion(
    project_root: Path,
    operations_root: Path,
    manager: FileSystemManager,
    path: Path,
    record: CompletionOperationRecord,
    cause: str,
) -> str | None:
    """Restore operation-owned state or persist a precise recovery requirement."""
    try:
        _restore_archive(project_root, record)
        await _restore_files(project_root, operations_root, manager, record)
        save_record_phase(path, record, CompletionPhase.ROLLED_BACK, cause)
        return None
    except (
        FileConflictError,
        FileLockTimeoutError,
        GitConflictError,
        OSError,
        ValueError,
    ) as exc:
        detail = f"{cause}; rollback failed: {exc}"
        try:
            save_record_phase(path, record, CompletionPhase.RECOVERY_REQUIRED, detail)
        except OSError:
            pass
        return detail


def completed_state_present(
    project_root: Path, record: CompletionOperationRecord, operations_root: Path
) -> bool:
    """Verify semantic completion while allowing unrelated later file edits."""
    request = record.request
    if isinstance(request, ReversibleArchiveRequest):
        from cortex.tools.plans.reversible_archive_recovery import (
            reversible_state_present,
        )

        return reversible_state_present(project_root, record, request)
    if isinstance(request, (CancellationRequest, CompletedArchiveRequest)):
        return _archived_state_present(project_root, record)
    resolved = resolve_archive_paths(project_root, record)
    if not _completion_entries_present(project_root, request, resolved):
        return False
    if resolved is None:
        _validate_roadmap_only_completion(project_root, operations_root, record)
        return True
    source, destination = resolved
    if not destination.is_file() or source.exists():
        return False
    content = destination.read_text(encoding="utf-8")
    return (
        replace_plan_frontmatter_status(content, PlanStatus.DONE) == content
        and acceptance_error(content, complete=True) is None
    )


def _validate_roadmap_only_completion(
    root: Path, operations_root: Path, record: CompletionOperationRecord
) -> None:
    line = record.roadmap_line_removed
    if line is not None:
        roadmap = next(
            item for item in record.files if item.key == CompletionFileKey.ROADMAP
        )
        original = read_payload(operations_root, roadmap.before_payload)
        require_linked_plan_completion(root, original, line)


def _completion_entries_present(
    project_root: Path, request: CompletionRequest, move: tuple[Path, Path] | None
) -> bool:
    mem = get_cortex_path(project_root, CortexResourceType.MEMORY_BANK)
    roadmap = read_required_text(mem / MemoryBankFile.ROADMAP, mem)
    active = read_required_text(mem / MemoryBankFile.ACTIVE_CONTEXT, mem)
    active_line = (
        f"- ✅ **{request.plan_title}** - COMPLETE "
        f"({request.completion_date}) - {request.summary}"
    )
    progress_line = f"- {request.progress_entry}"
    if move:
        active_line = relocated_markdown(
            project_root, mem / MemoryBankFile.ACTIVE_CONTEXT, active_line, *move
        )
        progress_line = relocated_markdown(
            project_root, mem / MemoryBankFile.PROGRESS, progress_line, *move
        )
        identity = move[0].relative_to(project_root).as_posix()
        registered = find_live_plan_registration_line(roadmap, identity)
    else:
        registered = find_roadmap_bullet_line(roadmap, request.plan_title)
    if registered is not None or active_line not in active.splitlines():
        return False
    if request.progress_entry:
        progress = read_required_text(mem / MemoryBankFile.PROGRESS, mem)
        if progress_line not in progress.splitlines():
            return False
    return True


def _archived_state_present(root: Path, record: CompletionOperationRecord) -> bool:
    """Confirm the exact archived artifact and allow unrelated roadmap edits."""
    from cortex.tools.plans.cancellation_prepare import rewrite_cancelled_roadmap

    paths = resolve_archive_paths(root, record)
    assert paths is not None
    source, destination = paths
    if source.exists() or not destination.is_file():
        return False
    plan = next(item for item in record.files if item.key == CompletionFileKey.PLAN)
    if hash_text(read_transaction_text(destination, True)) != plan.after_hash:
        return False
    if isinstance(record.request, CompletedArchiveRequest):
        return True
    memory = get_cortex_path(root, CortexResourceType.MEMORY_BANK)
    roadmap = memory / MemoryBankFile.ROADMAP
    before = read_required_text(roadmap, memory, exact=True)
    after, _ = rewrite_cancelled_roadmap(before, roadmap, source, destination, root)
    return before == after
