"""One conflict assessment for read-only previews and workflow rollback."""

from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field, computed_field

from cortex.core.file_snapshot import FileStateCache, SnapshotEntry, SnapshotManifest
from cortex.core.snapshot_image import FileSnapshot, install_file, prepare_file


class RestoreAction(StrEnum):
    SKIP = "skip"
    DONE = "restored"
    REPLACE = "replace"
    CREATE = "create"
    REMOVE = "remove"


class RollbackReport(BaseModel):
    """Bounded decisions only. File bytes never enter tool responses."""

    snapshot_id: str
    preview: bool
    actions: dict[str, RestoreAction] = Field(default_factory=dict)
    conflicts: list[str] = Field(default_factory=list)
    restored: list[str] = Field(default_factory=list)

    @computed_field
    @property
    def status(self) -> str:
        return "conflict" if self.conflicts else "ok"


def _action(entry: SnapshotEntry) -> RestoreAction:
    if entry.after is None:
        return RestoreAction.SKIP
    if entry.before.content is None:
        return RestoreAction.REMOVE
    if entry.after.content is None:
        return RestoreAction.CREATE
    return RestoreAction.REPLACE


def _verified_action(entry: SnapshotEntry) -> RestoreAction:
    current = FileSnapshot.from_path(entry.path, staged_link=entry.staged_link)
    if entry.prepared is not None and current == entry.prepared:
        return RestoreAction.DONE
    if entry.restored or current != (entry.after or entry.before):
        raise ValueError(f"File ownership conflict: {entry.path}")
    return _action(entry)


def inspect_rollback(manifest: SnapshotManifest, *, preview: bool) -> RollbackReport:
    """Check every path before allowing any writes, even on a resumed run."""
    if not any(item.after for item in manifest.files):
        raise ValueError("No verified workflow changes")
    result = RollbackReport(snapshot_id=manifest.operation, preview=preview)
    for entry in manifest.files:
        result.actions[str(entry.path)] = _action(entry)
        try:
            entry.check_parent(manifest.root)
            result.actions[str(entry.path)] = _verified_action(entry)
        except (OSError, ValueError) as exc:
            result.conflicts.append(str(exc))
    try:
        manifest.check_git()
    except (OSError, ValueError) as exc:
        result.conflicts.append(str(exc))
    return result


def _restore_entry(
    manifest: SnapshotManifest, entry: SnapshotEntry, record: Path
) -> None:
    after = entry.after
    if after is None:
        return
    before = entry.before
    staged = (
        prepare_file(record.parent, before.content, before.mode)
        if before.content is not None
        else None
    )
    try:
        # AI: On restart only this prepared inode (or the intended absence)
        # can prove a replacement finished before the completion write.
        entry.prepared = FileSnapshot.prepared(staged, before.content, before.mode)
        entry.staged_link = staged if after.content is None else None
        manifest.save(record)
        manifest.check_git()
        entry.check_parent(manifest.root)
        if staged:
            entry.prepared.require(staged)
        install_file(entry.path, staged, after)
        entry.prepared.require(entry.path)
    finally:
        if staged:
            staged.unlink(missing_ok=True)


def _finish_creation(manifest: SnapshotManifest, entry: SnapshotEntry) -> None:
    if entry.staged_link is None or entry.prepared is None:
        return
    entry.check_parent(manifest.root)
    if _verified_action(entry) != RestoreAction.DONE:
        raise ValueError(f"Interrupted creation changed: {entry.path}")
    # AI: Remove only the private staging name recorded in the journal.
    entry.staged_link.unlink(missing_ok=True)
    entry.prepared.require(entry.path)
    entry.staged_link = None


def restore_snapshot(cache: FileStateCache, snapshot_id: str) -> RollbackReport:
    """Preflight all paths under the same writer claim, then resume by journal."""
    with cache.claim(snapshot_id):
        manifest = cache.load(snapshot_id)
        record = cache.record(snapshot_id)
        report = inspect_rollback(manifest, preview=False)
        if report.conflicts:
            return report
        for entry in manifest.files:
            action = report.actions[str(entry.path)]
            if action == RestoreAction.SKIP or entry.restored:
                continue
            if action != RestoreAction.DONE:
                _restore_entry(manifest, entry, record)
                report.restored.append(str(entry.path))
            _finish_creation(manifest, entry)
            entry.restored = True
            manifest.save(record)
        report.conflicts = inspect_rollback(manifest, preview=False).conflicts
        return report
