"""Find missing plan destinations and prepare minimal Markdown replacements."""

import hashlib
import json
import os
from enum import StrEnum
from pathlib import Path
from urllib.parse import unquote, urlsplit

from pydantic import Field

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.plan_archive_category import ReversibleArchiveCategory
from cortex.core.plan_identity import (
    PlanIdentityIndex,
    build_plan_identity_index,
    is_plan_document,
)
from cortex.tools.files.artifact_migration_inventory import (
    editable_reference,
    reference_files,
)
from cortex.tools.files.artifact_migration_links import relocated_target
from cortex.tools.files.artifact_migration_markdown import (
    destination_spans,
    unescape_destination,
)
from cortex.tools.models_base import StrictBaseModel
from cortex.tools.plans.archive_links import preserve_verified_definitions
from cortex.tools.plans.completion_archive import (
    CANCELLED_ARCHIVE_SUBDIR,
    archive_subdir_for_plan,
)
from cortex.tools.plans.completion_transaction_io import (
    hash_text,
    validate_contained_path,
)
from cortex.tools.plans.completion_transaction_models import (
    CompletionFileKey,
    PreparedCompletionFile,
)


class UnresolvedReason(StrEnum):
    """Why a missing path cannot be repaired with archive evidence."""

    AMBIGUOUS = "ambiguous"
    NO_ARCHIVED_PLAN = "no_archived_plan"


class ArchiveLinkFinding(StrictBaseModel):
    """One missing destination, with its proposed replacement or refusal."""

    file: str
    line: int
    old: str
    new: str | None = None
    reason: UnresolvedReason | None = None


class ArchiveLinkScan(StrictBaseModel):
    """Exact text edits and locations for a single project scan."""

    scanned_files: int = 0
    repairs: list[ArchiveLinkFinding] = Field(default_factory=list[ArchiveLinkFinding])
    unresolved: list[ArchiveLinkFinding] = Field(
        default_factory=list[ArchiveLinkFinding]
    )
    edits: list[PreparedCompletionFile] = Field(
        default_factory=list[PreparedCompletionFile]
    )

    def verify_targets(self, root: Path) -> None:
        """Refuse success if a target disappeared or became ambiguous during apply."""
        if not self.repairs:
            return
        plans = get_cortex_path(root, CortexResourceType.PLANS)
        validate_contained_path(plans, root)
        identities = build_plan_identity_index(plans)
        for repair in self.repairs:
            assert repair.new is not None
            link = urlsplit(unescape_destination(repair.new))
            path = (root / repair.file).parent / unquote(link.path)
            target = Path(os.path.abspath(path))
            row = identities.unique.get(target.stem)
            if row is None or not row.archived or row.path != target:
                raise ValueError(f"Archived plan changed during repair: {target}")

    def digest(self, root: Path) -> str:
        """Bind a preview to the workspace and every changed byte."""
        changes = [
            (
                item.path.relative_to(root).as_posix(),
                hash_text(item.before),
                hash_text(item.after),
            )
            for item in self.edits
        ]
        return hashlib.sha256(json.dumps([str(root), changes]).encode()).hexdigest()


class _ArchiveIndex(StrictBaseModel):
    root: Path
    plans: Path
    archive: Path
    identities: PlanIdentityIndex
    slug: str | None


def _plan_location(index: _ArchiveIndex, path: Path, raw: Path, target: Path) -> bool:
    """Require plan-path evidence instead of guessing from filenames."""
    if target.parent == index.plans:
        return True
    if target.is_relative_to(index.archive):
        if not path.is_relative_to(index.archive) or raw.is_absolute():
            return True
        # AI: Moving a plan changes the base of sibling links. A missing
        # ../docs/x.md is still a documentation link, even inside the archive.
        parts = tuple(part for part in raw.parts if part != "..")
        return (
            len(parts) == 1
            or parts[0] in {index.archive.name, index.plans.name}
            or target.parent.relative_to(index.archive).as_posix()
            in {
                CANCELLED_ARCHIVE_SUBDIR,
                *ReversibleArchiveCategory,
                archive_subdir_for_plan(raw.name),
            }
            or parts[:2] == index.plans.relative_to(index.root).parts
        )
    if raw.is_absolute() or ".." in raw.parts:
        return False
    if path.is_relative_to(index.plans.parent) and raw.parts[0] == index.plans.name:
        return len(raw.parts) == 2 or raw.parts[1] == index.archive.name
    project_path = index.root / raw
    return project_path.parent == index.plans or project_path.is_relative_to(
        index.archive
    )


def _missing_plan_path(index: _ArchiveIndex, path: Path, link: str) -> Path | None:
    try:
        parsed = urlsplit(unescape_destination(link))
        if parsed.scheme or parsed.netloc or not parsed.path:
            return None
        raw = Path(unquote(parsed.path, errors="strict"))
    except ValueError:
        return None
    if (
        "\x00" in str(raw)
        or not is_plan_document(raw)
        or (index.slug and index.slug != raw.stem)
    ):
        return None
    target = Path(os.path.abspath(path.parent / raw))
    if not target.is_relative_to(index.root) or not _plan_location(
        index, path, raw, target
    ):
        return None
    # AI: Never infer a missing file from a permission error or a symlink.
    validate_contained_path(path.parent / raw, index.root)
    if (path.parent / raw).resolve() != target:
        return None
    try:
        _ = target.stat()
    except FileNotFoundError:
        return target
    return None


def _replacement(
    index: _ArchiveIndex, path: Path, old: Path, finding: ArchiveLinkFinding
) -> None:
    row = index.identities.unique.get(old.stem)
    if old.stem in index.identities.ambiguous:
        finding.reason = UnresolvedReason.AMBIGUOUS
    elif row is None or not row.archived or row.path.name != old.name:
        finding.reason = UnresolvedReason.NO_ARCHIVED_PLAN
    else:
        validate_contained_path(row.path, index.root)
        if not row.path.is_file():
            raise ValueError(f"Archived plan disappeared: {row.relative_path}")
        finding.new = relocated_target(
            finding.old, path, path, {old: row.path}, index.root
        )
        if not finding.new:
            raise ValueError(f"Cannot render link to {row.relative_path}")


def _repair_text(
    index: _ArchiveIndex, path: Path, before: str, scan: ArchiveLinkScan
) -> str:
    pieces: list[str] = []
    offset = 0
    for start, end in destination_spans(before):
        link = before[start:end]
        old = _missing_plan_path(index, path, link)
        if old is None:
            continue
        finding = ArchiveLinkFinding(
            file=path.relative_to(index.root).as_posix(),
            line=before.count("\n", 0, start) + 1,
            old=link,
        )
        _replacement(index, path, old, finding)
        if finding.new is None:
            scan.unresolved.append(finding)
            continue
        if start < offset:
            raise ValueError(f"Overlapping Markdown links in {path}")
        pieces.extend((before[offset:start], finding.new))
        offset = end
        scan.repairs.append(finding)
    if not pieces:
        return before
    pieces.append(before[offset:])
    linked = "".join(pieces)
    if path.is_relative_to(index.plans):
        return preserve_verified_definitions(before, linked)
    return linked


def scan_archive_links(root: Path, slug: str | None) -> ArchiveLinkScan:
    """Inventory live and archived plans once, then inspect editable references."""
    plans = get_cortex_path(root, CortexResourceType.PLANS)
    archive = get_cortex_path(root, CortexResourceType.PLANS_ARCHIVE)
    validate_contained_path(archive, root)
    index = _ArchiveIndex(
        root=root,
        plans=plans,
        archive=archive,
        identities=build_plan_identity_index(plans),
        slug=slug,
    )
    scan = ArchiveLinkScan()
    for path in reference_files(root):
        if not editable_reference(root, path):
            continue
        scan.scanned_files += 1
        data = path.read_bytes()
        if b".md" not in data.lower() and b"%" not in data and b"\\" not in data:
            continue
        before = data.decode()
        after = _repair_text(index, path, before, scan)
        if before != after:
            scan.edits.append(
                PreparedCompletionFile(
                    key=CompletionFileKey.REFERENCE,
                    path=path,
                    before=before,
                    after=after,
                )
            )
    return scan
