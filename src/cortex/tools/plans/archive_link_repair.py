"""Preview or repair stale links to archived plans through the Plan tool."""

import asyncio
from pathlib import Path

from pydantic import Field

from cortex.core.context_logging import MCPContext
from cortex.core.exceptions import FileLockTimeoutError
from cortex.core.file_system import FileSystemManager
from cortex.core.models import OperationStatus
from cortex.core.usage_context import get_or_resolve_project_root
from cortex.tools.models_base import StrictBaseModel
from cortex.tools.plans.archive_link_scan import (
    ArchiveLinkFinding,
    ArchiveLinkScan,
    scan_archive_links,
)
from cortex.tools.plans.archive_links import validate_reference_path
from cortex.tools.plans.completion_io import write_owned_reference
from cortex.tools.plans.completion_transaction_io import completion_lock, hash_text
from cortex.tools.plans.completion_transaction_models import PreparedCompletionFile
from cortex.tools.plans.reversible_archive_paths import archive_plan_filename

_DETAIL_LIMIT = 100
_REPAIR_ERRORS = (OSError, ValueError, FileLockTimeoutError)


class _RepairOptions(StrictBaseModel):
    dry_run: bool = True
    expected_preview_digest: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")


class _RepairResult(StrictBaseModel):
    status: OperationStatus
    dry_run: bool
    scanned_files: int = 0
    affected_files: int = 0
    repairable_links: int = 0
    repaired_links: int = 0
    unresolved_links: int = 0
    preview_digest: str | None = None
    repairs: list[ArchiveLinkFinding] = Field(default_factory=list[ArchiveLinkFinding])
    unresolved: list[ArchiveLinkFinding] = Field(
        default_factory=list[ArchiveLinkFinding]
    )
    error: str | None = None


def _report(root: Path, scan: ArchiveLinkScan, dry_run: bool) -> str:
    result = _RepairResult(
        status=OperationStatus.SUCCESS,
        dry_run=dry_run,
        scanned_files=scan.scanned_files,
        affected_files=len(scan.edits),
        repairable_links=len(scan.repairs),
        repaired_links=0 if dry_run else len(scan.repairs),
        unresolved_links=len(scan.unresolved),
        preview_digest=scan.digest(root),
        repairs=scan.repairs[:_DETAIL_LIMIT],
        unresolved=scan.unresolved[:_DETAIL_LIMIT],
    )
    return result.model_dump_json(exclude_none=True)


async def _rollback(
    manager: FileSystemManager, written: list[PreparedCompletionFile]
) -> None:
    conflicts: list[str] = []
    for item in reversed(written):
        try:
            await write_owned_reference(
                manager, item.path, item.before, hash_text(item.after), True
            )
        except _REPAIR_ERRORS:
            conflicts.append(str(item.path))
    if conflicts:
        raise ValueError(f"Archive link repair rollback conflict: {conflicts}")


async def _write_repairs(manager: FileSystemManager, scan: ArchiveLinkScan) -> None:
    written: list[PreparedCompletionFile] = []
    try:
        for item in scan.edits:
            await write_owned_reference(
                manager, item.path, item.after, hash_text(item.before), True
            )
            written.append(item)
        for item in written:
            root = manager.project_root
            path = validate_reference_path(root, item.path.relative_to(root).as_posix())
            if path.read_bytes() != item.after.encode():
                raise ValueError(
                    f"Reference changed during archive link repair: {path}"
                )
        await asyncio.to_thread(scan.verify_targets, manager.project_root)
    except (*_REPAIR_ERRORS, asyncio.CancelledError):
        await _rollback(manager, written)
        raise


async def _apply(root: Path, slug: str | None, expected: str | None) -> str:
    async with completion_lock(root) as (manager, _operations):
        scan = await asyncio.to_thread(scan_archive_links, root, slug)
        if expected is not None and scan.digest(root) != expected:
            raise ValueError("Stale archive link preview. Scan again before applying.")
        await _write_repairs(manager, scan)
        return _report(root, scan, False)


async def repair_archive_links(
    slug: str | None, content: str | None, ctx: MCPContext | None
) -> str:
    """Scan by default. An explicit apply repairs unique missing plan targets."""
    dry_run = True
    try:
        options = _RepairOptions.model_validate_json(content or "{}")
        dry_run = options.dry_run
        if slug is not None:
            _ = archive_plan_filename(slug)
        root = Path(await get_or_resolve_project_root(ctx)).absolute()
        if root != root.resolve():
            raise ValueError("Plan project root cannot traverse symlinks")
        if dry_run:
            scan = await asyncio.to_thread(scan_archive_links, root, slug)
            return _report(root, scan, True)
        return await _apply(root, slug, options.expected_preview_digest)
    except _REPAIR_ERRORS as exc:
        return _RepairResult(
            status=OperationStatus.ERROR, dry_run=dry_run, error=str(exc)
        ).model_dump_json(exclude_none=True)
