"""Bind completion journal files and payloads to their canonical request."""

from pathlib import Path

from cortex.core.constants import MemoryBankFile
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.tools.plans.completion_transaction_io import (
    hash_text,
    operation_id,
    read_payload,
    record_path,
    request_fingerprint,
)
from cortex.tools.plans.completion_transaction_models import (
    CancellationRequest,
    CompletionFileKey,
    CompletionFileRecord,
    CompletionOperationRecord,
    PlanArchiveRequest,
    ReversibleArchiveRequest,
    verify_archive_record_preimage,
)
from cortex.tools.plans.reversible_archive_paths import (
    reversible_archive_paths,
    reversible_move_paths,
)


def _required_file_keys(request: PlanArchiveRequest) -> set[CompletionFileKey]:
    if isinstance(request, ReversibleArchiveRequest):
        return {
            CompletionFileKey.PLAN,
            CompletionFileKey.ROADMAP,
            CompletionFileKey.ARCHIVE_HISTORY,
        }
    if isinstance(request, CancellationRequest):
        return {CompletionFileKey.PLAN, CompletionFileKey.ROADMAP}
    keys = {CompletionFileKey.ROADMAP, CompletionFileKey.ACTIVE_CONTEXT}
    if request.plan_file_name is not None:
        keys.add(CompletionFileKey.PLAN)
    if request.progress_entry is not None:
        keys.add(CompletionFileKey.PROGRESS)
    return keys


def _canonical_relative_path(
    project_root: Path, record: CompletionOperationRecord, key: CompletionFileKey
) -> str:
    request = record.request
    if isinstance(request, ReversibleArchiveRequest) and key in {
        CompletionFileKey.PLAN,
        CompletionFileKey.ARCHIVE_HISTORY,
    }:
        target = reversible_move_paths(
            project_root, request.plan_file_name, request.category, request.action
        )[0]
        if key == CompletionFileKey.ARCHIVE_HISTORY:
            target = reversible_archive_paths(
                project_root, request.plan_file_name, request.category
            )[2]
        return target.relative_to(project_root).as_posix()
    if key == CompletionFileKey.PLAN:
        name = request.plan_file_name
        if name is None:
            raise ValueError("Completion plan record has no plan filename")
        target = get_cortex_path(project_root, CortexResourceType.PLANS) / name
    else:
        memory = get_cortex_path(project_root, CortexResourceType.MEMORY_BANK)
        filename = {
            CompletionFileKey.ROADMAP: MemoryBankFile.ROADMAP,
            CompletionFileKey.ACTIVE_CONTEXT: MemoryBankFile.ACTIVE_CONTEXT,
            CompletionFileKey.PROGRESS: MemoryBankFile.PROGRESS,
        }[key]
        target = memory / filename
    return target.relative_to(project_root).as_posix()


def _validate_record_file(
    project_root: Path,
    operations_root: Path,
    record: CompletionOperationRecord,
    expected_op_id: str,
    item: CompletionFileRecord,
) -> None:
    if item.relative_path != _canonical_relative_path(project_root, record, item.key):
        raise ValueError("Completion operation record targets a noncanonical file")
    prefix = f"{expected_op_id}.{item.key.value}"
    if item.before_payload != f"{prefix}.before.txt":
        raise ValueError("Completion operation record has an invalid payload name")
    if item.after_payload != f"{prefix}.after.txt":
        raise ValueError("Completion operation record has an invalid payload name")
    before = read_payload(operations_root, item.before_payload)
    after = read_payload(operations_root, item.after_payload)
    if hash_text(before) != item.before_hash or hash_text(after) != item.after_hash:
        raise ValueError("Completion operation payload hash does not match its record")


def validate_record_consistency(
    project_root: Path,
    operations_root: Path,
    path: Path,
    record: CompletionOperationRecord,
    expected_op_id: str,
) -> None:
    """Reject a truncated or tampered record before replay or rollback."""
    if path != record_path(path.parent, expected_op_id):
        raise ValueError("Completion operation record path does not match request")
    if (
        record.operation_id != expected_op_id
        or operation_id(record.request) != expected_op_id
    ):
        raise ValueError(
            "Completion operation record identifier does not match request"
        )
    if record.request_fingerprint != request_fingerprint(record.request):
        raise ValueError("Completion operation record fingerprint is invalid")
    expected_keys = _required_file_keys(record.request)
    if {item.key for item in record.files} != expected_keys:
        raise ValueError("Completion operation record has an invalid file-key set")
    for item in record.files:
        if isinstance(record.request, ReversibleArchiveRequest):
            verify_archive_record_preimage(record.request, item)
        _validate_record_file(
            project_root, operations_root, record, expected_op_id, item
        )
