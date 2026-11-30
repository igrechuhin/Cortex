"""Replay verification for reversible operations in the shared completion journal."""

from pathlib import Path

from cortex.core.constants import MemoryBankFile
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.tools.plans.completion_transaction_io import (
    hash_text,
    read_record,
    read_required_text,
    resolve_archive_paths,
    resolve_record_file,
    reversible_operation_prefix,
)
from cortex.tools.plans.completion_transaction_models import (
    CompletionFileKey,
    CompletionOperationRecord,
    CompletionPhase,
    ReversibleArchiveAction,
    ReversibleArchiveRequest,
)
from cortex.tools.plans.register_helpers import find_live_plan_registration_line
from cortex.tools.plans.reversible_archive_prepare import read_archive_history


def require_clear_move_history(
    operations: Path, name: str | None, current_operation: str
) -> None:
    """Recover the original interrupted move before accepting another action."""
    if name is None:
        return
    prefix = reversible_operation_prefix(name)
    for path in operations.glob(f"{prefix}*.json"):
        if path.stem == current_operation:
            continue
        try:
            record = read_record(operations, path)
        except ValueError as exc:
            raise ValueError(
                f"Plan archive recovery found an invalid {path.stem} record"
            ) from exc
        if (
            record is not None
            and record.request.plan_file_name == name
            and isinstance(record.request, ReversibleArchiveRequest)
            and record.phase
            not in {CompletionPhase.COMPLETED, CompletionPhase.ROLLED_BACK}
        ):
            raise ValueError(
                f"Plan archive recovery needs the original operation {record.operation_id}"
            )


def reversible_state_present(
    root: Path, record: CompletionOperationRecord, request: ReversibleArchiveRequest
) -> bool:
    """Trust only the current completed transition for an identical retry."""
    paths = resolve_archive_paths(root, record)
    assert paths is not None
    source, destination = paths
    if source.exists() or not destination.is_file():
        return False
    files = {item.key: item for item in record.files}
    expected = files[CompletionFileKey.PLAN].after_hash
    if hash_text(read_required_text(destination, root, exact=True)) != expected:
        return False
    history_path = resolve_record_file(root, files[CompletionFileKey.ARCHIVE_HISTORY])
    history = read_archive_history(read_required_text(history_path, root, exact=True))
    if history.records[-1].request != request:
        return False
    roadmap = (
        get_cortex_path(root, CortexResourceType.MEMORY_BANK) / MemoryBankFile.ROADMAP
    )
    before = read_required_text(roadmap, root, exact=True)
    active = (
        source if request.action == ReversibleArchiveAction.ARCHIVE else destination
    )
    has_live_row = (
        find_live_plan_registration_line(before, active.relative_to(root).as_posix())
        is not None
    )
    return has_live_row == (request.action == ReversibleArchiveAction.RESTORE)
