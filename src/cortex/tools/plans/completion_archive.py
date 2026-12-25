"""Archive logic for plan completion.

Handles moving completed plan files to appropriate archive subdirectories,
and removing the completed task's roadmap entry.
"""

import asyncio
import re
from pathlib import Path

from cortex.core.constants import MemoryBankFile
from cortex.core.models import PlanStatus
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.plan_acceptance import acceptance_error, uses_plan_acceptance
from cortex.core.plan_metadata import (
    has_cancelled_plan_status,
    read_plan_status_metadata,
)
from cortex.tools.plans.archive_links import relocated_markdown
from cortex.tools.plans.completion_transaction_io import (
    read_required_text,
    validate_contained_path,
)
from cortex.tools.plans.completion_transaction_models import (
    CompletedArchiveRequest,
    CompletionFileKey,
    PreparedCompletionFile,
    PreparedPlanArchive,
)
from cortex.tools.plans.entries_content import (
    extract_plan_path_from_bullet,
    remove_line_at,
)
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


def _canonical_done(content: str) -> bool:
    metadata = read_plan_status_metadata(content)
    return metadata.recognized and metadata.status == PlanStatus.DONE


def _archive_candidate(content: str) -> bool:
    if has_cancelled_plan_status(content):
        return False
    if uses_plan_acceptance(content):
        return _canonical_done(content)
    return re.search(r"status:\s*[\"']?COMPLETE", content[:500], re.I) is not None


def _prepare_roadmap(root: Path, move: PreparedPlanArchive, versioned: bool) -> None:
    path = _roadmap_path(root)
    before = read_required_text(path, root, exact=True)
    identity = move.source.relative_to(root).as_posix()
    line = find_live_plan_registration_line(before, identity)
    after = remove_line_at(before, line) if line is not None else before
    if line is None and not versioned:
        after = remove_roadmap_entry_for_plan(before, move.source.name)
    move.roadmap_line_removed = line
    move.files.append(
        PreparedCompletionFile(
            key=CompletionFileKey.ROADMAP,
            path=path,
            before=before,
            after=after,
        )
    )


def prepare_completed_archive(
    root: Path, request: CompletedArchiveRequest
) -> PreparedPlanArchive:
    """Recheck eligibility and prepare the same recoverable move as completion."""
    from cortex.tools.plans.completion_transaction_prepare import plan_archive_paths

    source, destination = plan_archive_paths(root, request)
    assert source is not None and destination is not None
    validate_contained_path(destination, root)
    if destination.exists():
        raise FileExistsError(f"Archive destination already exists: {destination}")
    before = read_required_text(source, root, exact=True)
    if not (_archive_candidate(before) or _canonical_done(before)):
        raise ValueError("Completion archive requires a recognized DONE status")
    if error := acceptance_error(before, complete=True):
        raise ValueError(error)
    after = relocated_markdown(root, source, before, source, destination)
    if error := acceptance_error(after, complete=True):
        raise ValueError(error)
    plan = PreparedCompletionFile(
        key=CompletionFileKey.PLAN, path=source, before=before, after=after
    )
    move = PreparedPlanArchive(
        source=source, destination=destination, files=[plan], roadmap_line_removed=None
    )
    if request.has_roadmap != _roadmap_path(root).exists():
        raise ValueError("Roadmap existence changed before archive")
    if request.has_roadmap:
        _prepare_roadmap(root, move, uses_plan_acceptance(before))
    return move


async def archive_completed_plan(
    root: Path, name: str
) -> tuple[str | None, str | None]:
    """Archive one eligible file with conflict checks and recovery for every edit."""
    from cortex.tools.plans.completion_transaction import run_completion_transaction
    from cortex.tools.plans.completion_transaction_prepare import (
        validate_plan_file_name,
    )

    try:
        _ = validate_plan_file_name(name)
    except ValueError as exc:
        return None, str(exc)
    request = CompletedArchiveRequest(
        plan_file_name=name, has_roadmap=_roadmap_path(root).exists()
    )
    result = await run_completion_transaction(root, request)
    return result.archive_path, result.error


def archive_plan_file(root: Path, plan_file_name: str) -> tuple[str | None, str | None]:
    """Synchronous entry point for an individual completed plan."""
    return asyncio.run(archive_completed_plan(root, plan_file_name))


async def archive_completed_plans(root: Path) -> tuple[list[str], list[str]]:
    """Archive each eligible plan, resolving later moves against earlier ones."""
    plans = get_cortex_path(root, CortexResourceType.PLANS)
    archived: list[str] = []
    errors: list[str] = []
    for path in sorted(plans.glob("*.md")):
        try:
            if not _archive_candidate(read_required_text(path, root)):
                continue
            destination, error = await archive_completed_plan(root, path.name)
        except (OSError, ValueError) as exc:
            errors.append(f"{path.name}: {exc}")
            continue
        if error:
            errors.append(f"{path.name}: {error}")
        elif destination:
            archived.append(path.name)
    return archived, errors
