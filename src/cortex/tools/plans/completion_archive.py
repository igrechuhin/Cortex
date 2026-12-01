"""Archive logic for plan completion.

Handles moving completed plan files to appropriate archive subdirectories,
and removing the completed task's roadmap entry.
"""

import re
import shutil
from pathlib import Path

from cortex.core.constants import MemoryBankFile
from cortex.core.exceptions import FileLockTimeoutError
from cortex.core.file_system import FileSystemManager
from cortex.core.models import PlanStatus
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.plan_acceptance import acceptance_error, uses_plan_acceptance
from cortex.core.plan_metadata import (
    has_cancelled_plan_status,
    read_plan_status_metadata,
)
from cortex.tools.plans.entries_content import extract_plan_path_from_bullet
from cortex.tools.plans.register_helpers import find_live_plan_registration_line

CANCELLED_ARCHIVE_SUBDIR = "Cancelled"


def archive_subdir_for_plan(filename: str) -> str | None:
    """Return archive subdir relative to plans/archive/ from plan filename, or None if unknown."""
    name = filename.strip()
    if not name or "/" in name or "\\" in name:
        return None
    if name.startswith("session-optimization-") and name.endswith(".md"):
        return "SessionOptimization"
    if "investigate" in name.lower() and name.endswith(".md"):
        match = re.search(r"(\d{8})", name)
        if match:
            d = match.group(1)
            return f"Investigations/{d[:4]}-{d[4:6]}-{d[6:8]}"
        return "Investigations"
    phase_match = re.match(r"phase-(\d+)-", name, re.IGNORECASE)
    if phase_match and name.endswith(".md"):
        return f"Phase{phase_match.group(1)}"
    return "Other"


def remove_roadmap_entry_for_plan(content: str, plan_file_name: str) -> str:
    """Remove only bullets whose canonical plan identity is the archived plan."""
    target = f".cortex/plans/{plan_file_name}"
    eligible = re.compile(
        r"^- .*Plan:\s*`plans/" + re.escape(plan_file_name) + r"`",
        flags=re.IGNORECASE,
    )
    return "".join(
        line
        for line in content.splitlines(keepends=True)
        if not (eligible.match(line) and extract_plan_path_from_bullet(line) == target)
    )


def _roadmap_path(root: Path) -> Path:
    memory = get_cortex_path(root, CortexResourceType.MEMORY_BANK)
    return memory / MemoryBankFile.ROADMAP


def _remove_roadmap_entry(root: Path, plan_file_name: str) -> None:
    """Remove the roadmap bullet for this plan file; best-effort, non-blocking."""
    from cortex.tools.plans.corruption import fix_roadmap_content_if_needed

    roadmap_path = _roadmap_path(root)
    try:
        content = roadmap_path.read_text(encoding="utf-8")
        new_content = remove_roadmap_entry_for_plan(content, plan_file_name)
        if new_content != content:
            fixed = fix_roadmap_content_if_needed(new_content)
            _ = roadmap_path.write_text(fixed, encoding="utf-8")
    except OSError:
        pass


def archive_plan_file(root: Path, plan_file_name: str) -> tuple[str | None, str | None]:
    """Move plan file to archive and remove its roadmap entry. Returns (archive_path, error)."""
    if Path(plan_file_name).name != plan_file_name:
        return (None, "plan_file_name must be a single filename (no path components)")
    plans_dir = get_cortex_path(root, CortexResourceType.PLANS)
    source = plans_dir / plan_file_name
    if not source.exists():
        return (None, f"Plan file not found: {plan_file_name}")
    try:
        content = source.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return (None, f"Failed to read plan file: {exc}")
    versioned = uses_plan_acceptance(content)
    if versioned:
        if not _canonical_done(content):
            return (None, "Completion archive requires a recognized DONE status")
        if error := acceptance_error(content, complete=True):
            return (None, error)
    return _archive_validated_plan(root, source, versioned)


def _archive_validated_plan(
    root: Path, source: Path, versioned: bool
) -> tuple[str | None, str | None]:
    plan_file_name = source.name
    subdir = archive_subdir_for_plan(plan_file_name)
    if subdir is None:
        return (None, f"Cannot determine archive location for: {plan_file_name}")
    plans_archive_root = get_cortex_path(root, CortexResourceType.PLANS_ARCHIVE)
    archive_dir = plans_archive_root / subdir
    dest = archive_dir / plan_file_name
    try:
        if versioned:
            _archive_versioned_plan(root, source, dest)
            return (str(dest), None)
        else:
            archive_dir.mkdir(parents=True, exist_ok=True)
            _ = shutil.move(str(source), str(dest))
    except (OSError, ValueError) as e:
        return (None, f"Failed to move plan file: {e}")
    if source.exists():
        try:
            _ = source.unlink()
        except OSError:
            pass
    _remove_roadmap_entry(root, plan_file_name)
    return (str(dest), None)


def _versioned_roadmap_edit(root: Path, source: Path) -> tuple[bytes, bytes] | None:
    from cortex.tools.plans.completion_transaction_io import validate_contained_path

    roadmap = _roadmap_path(root)
    validate_contained_path(roadmap, root)
    if not roadmap.is_file():
        return None
    before = roadmap.read_bytes()
    content = before.decode()
    identity = source.relative_to(root).as_posix()
    line = find_live_plan_registration_line(content, identity)
    if line is None:
        return None
    lines = content.splitlines(keepends=True)
    del lines[line - 1]
    return before, "".join(lines).encode()


def _archive_versioned_plan(root: Path, source: Path, destination: Path) -> None:
    from cortex.tools.files.document_patch_operations import write_existing_document
    from cortex.tools.files.guarded_mutation_evidence import GuardedMutationEvidence
    from cortex.tools.plans.completion_transaction_io import validate_contained_path

    validate_contained_path(source, root)
    validate_contained_path(destination, root)
    roadmap = _roadmap_path(root)
    edit = _versioned_roadmap_edit(root, source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.hardlink_to(source)
    try:
        source.unlink()
        if edit is not None:
            relative = roadmap.relative_to(root).as_posix()
            write_existing_document(
                root, relative, roadmap, *edit, GuardedMutationEvidence()
            )
    except (OSError, ValueError):
        if not source.exists():
            source.hardlink_to(destination)
        destination.unlink()
        raise


def _canonical_done(content: str) -> bool:
    metadata = read_plan_status_metadata(content)
    return metadata.recognized and metadata.status == PlanStatus.DONE


def _archive_candidate(content: str) -> bool:
    if has_cancelled_plan_status(content):
        return False
    if uses_plan_acceptance(content):
        return _canonical_done(content)
    return re.search(r"status:\s*[\"']?COMPLETE", content[:500], re.I) is not None


async def archive_completed_plans(root: Path) -> tuple[list[str], list[str]]:
    """Move eligible plans while serializing managed edits and reporting refusals."""
    from cortex.tools.plans.completion_transaction_io import completion_lock

    roadmap = _roadmap_path(root)
    async with completion_lock(root) as (manager, _operations_root):
        lock = roadmap.with_suffix(".md.lock")
        await manager.acquire_lock(lock)
        try:
            return await _archive_completed_under_roadmap_lock(root, manager)
        finally:
            await manager.release_lock(lock)


async def _archive_completed_under_roadmap_lock(
    root: Path, manager: FileSystemManager
) -> tuple[list[str], list[str]]:
    plans = get_cortex_path(root, CortexResourceType.PLANS)
    archived: list[str] = []
    errors: list[str] = []
    for path in sorted(plans.glob("*.md")):
        lock = path.with_suffix(".md.lock")
        try:
            await manager.acquire_lock(lock)
            try:
                if not _archive_candidate(path.read_text(encoding="utf-8")):
                    continue
                destination, error = archive_plan_file(root, path.name)
            finally:
                await manager.release_lock(lock)
        except (OSError, UnicodeError, FileLockTimeoutError) as exc:
            errors.append(f"{path.name}: {exc}")
            continue
        if error:
            errors.append(f"{path.name}: {error}")
        elif destination:
            archived.append(path.name)
    return archived, errors
