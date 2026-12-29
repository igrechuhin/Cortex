"""Session-scoped, versioned workflow snapshots with verified file ownership."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, ValidationError

from cortex.core.snapshot_git import SnapshotGit
from cortex.core.snapshot_image import (
    MAX_FILE_BYTES,
    MAX_TOTAL_BYTES,
    FileSnapshot,
    checked_path,
    checked_targets,
    directory_id,
    install_file,
    prepare_file,
)


class SnapshotEntry(BaseModel):
    """An after-image exists only when the workflow itself performed a write."""

    model_config = ConfigDict(extra="forbid")
    path: Path
    parent_id: tuple[int, int]
    before: FileSnapshot
    after: FileSnapshot | None = None
    prepared: FileSnapshot | None = None
    staged_link: Path | None = None
    restored: bool = False

    def check_parent(self, root: Path) -> None:
        target = checked_path(root, self.path)
        if directory_id(target.parent) != self.parent_id:
            raise ValueError(f"Parent changed: {target}")


class SnapshotManifest(BaseModel):
    """Operation-scoped evidence. No unversioned or partially parsed fallback."""

    model_config = ConfigDict(extra="forbid")
    version: int
    operation: str
    session: Path
    pipeline: str
    root: Path
    root_id: tuple[int, int]
    git: SnapshotGit | None
    files: list[SnapshotEntry]

    def check_git(self) -> None:
        paths = [entry.path.relative_to(self.root).as_posix() for entry in self.files]
        SnapshotGit.verify(self.root, paths, self.git)

    def save(self, record: Path) -> None:
        raw = self.model_dump_json().encode()
        data = hashlib.sha256(raw).hexdigest().encode() + b"\n" + raw
        staged = prepare_file(record.parent, data, 0o600)
        try:
            _ = staged.replace(record)
            fd = os.open(record.parent, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            staged.unlink(missing_ok=True)

    @classmethod
    def read(cls, record: Path) -> SnapshotManifest:
        info = record.lstat()
        if (
            not record.is_file()
            or info.st_nlink != 1
            or info.st_size > MAX_TOTAL_BYTES * 5
        ):
            raise ValueError("Invalid snapshot evidence")
        digest, _, raw = record.read_bytes().partition(b"\n")
        if hashlib.sha256(raw).hexdigest().encode() != digest:
            raise ValueError("Incomplete snapshot evidence")
        try:
            return cls.model_validate_json(raw, strict=True)
        except ValidationError as exc:
            raise ValueError("Unsupported snapshot evidence") from exc


class FileStateCache:
    """Explicit workflow writes are the only way to establish ownership."""

    def __init__(
        self,
        session_dir: Path,
        root: Path,
        pipeline: str,
        lock: Callable[[Path], AbstractContextManager[None]] | None = None,
    ) -> None:
        self.lock = lock
        self.root = root.resolve(strict=True)
        self.session = checked_path(self.root, session_dir)
        self.pipeline = pipeline
        self.store = self.session / "snapshots"

    def claim(self, snapshot_id: str) -> AbstractContextManager[None]:
        record = self.record(snapshot_id)
        if not record.is_file():
            raise ValueError("Missing snapshot evidence")
        return self.lock(record) if self.lock else nullcontext()

    def record(self, snapshot_id: str) -> Path:
        if not re.fullmatch(r"[0-9]{20}-[a-f0-9]{32}", snapshot_id):
            raise ValueError("Unknown or legacy snapshot id")
        return checked_path(self.root, self.store / snapshot_id / "manifest")

    def snapshot(self, paths: list[Path]) -> str:
        targets = checked_targets(self.root, self.session, paths)
        git = SnapshotGit.capture(
            self.root, [p.relative_to(self.root).as_posix() for p in targets]
        )
        entries: list[SnapshotEntry] = []
        total = 0
        for target in targets:
            parent = directory_id(target.parent)
            image = FileSnapshot.from_path(target)
            total += len(image.content or b"")
            if total > MAX_TOTAL_BYTES:
                raise ValueError("Snapshot exceeds byte budget")
            entries.append(SnapshotEntry(path=target, parent_id=parent, before=image))
        snapshot_id = datetime.now(UTC).strftime("%Y%m%d%H%M%S%f") + "-" + uuid4().hex
        record = self.record(snapshot_id)
        manifest = SnapshotManifest(
            version=1,
            operation=snapshot_id,
            session=self.session,
            pipeline=self.pipeline,
            root=self.root,
            root_id=directory_id(self.root),
            git=git,
            files=entries,
        )
        record.parent.mkdir(mode=0o700, parents=True)
        manifest.save(record)
        return snapshot_id

    def load(self, snapshot_id: str) -> SnapshotManifest:
        record = self.record(snapshot_id)
        manifest = SnapshotManifest.read(record)
        if (
            manifest.version != 1
            or manifest.operation != snapshot_id
            or manifest.session != self.session
            or manifest.pipeline != self.pipeline
            or manifest.root != self.root
            or manifest.root_id != directory_id(self.root)
        ):
            raise ValueError("Foreign or unsupported snapshot")
        paths = [entry.path for entry in manifest.files]
        if paths != checked_targets(self.root, self.session, paths):
            raise ValueError("Noncanonical snapshot path")
        for entry in manifest.files:
            if entry.staged_link is not None and (
                entry.staged_link.parent != record.parent
                or entry.prepared is None
                or entry.restored
                or entry.after is None
                or entry.after.content is not None
            ):
                raise ValueError("Invalid private staging link")
        return manifest

    def write_owned(
        self,
        snapshot_id: str,
        path: Path,
        content: bytes | None,
        mode: int | None = None,
    ) -> None:
        """Trusted workflow boundary. Never adopt an already modified file."""
        with self.claim(snapshot_id):
            manifest = self.load(snapshot_id)
            if any(entry.prepared for entry in manifest.files):
                raise ValueError("Rollback already started")
            self._write_once(manifest, path, content, mode)

    def _write_once(
        self,
        manifest: SnapshotManifest,
        path: Path,
        content: bytes | None,
        mode: int | None,
    ) -> None:
        target = checked_path(self.root, path)
        entry = next((item for item in manifest.files if item.path == target), None)
        if entry is None or entry.after is not None:
            raise ValueError(f"Target outside pending operation: {target}")
        entry.check_parent(self.root)
        entry.before.require(target)
        if mode is None:
            mode = entry.before.mode if entry.before.content is not None else 0o600
        if content == entry.before.content and (
            content is None or mode == entry.before.mode
        ):
            return
        total = sum(
            len(item.after.content or b"") for item in manifest.files if item.after
        )
        if not 0 <= mode <= 0o777 or len(content or b"") > min(
            MAX_FILE_BYTES, MAX_TOTAL_BYTES - total
        ):
            raise ValueError("Unsupported workflow edit")
        manifest.check_git()
        self._publish(entry, content, mode)
        manifest.save(self.record(manifest.operation))

    def _publish(self, entry: SnapshotEntry, content: bytes | None, mode: int) -> None:
        path = entry.path
        staged = (
            prepare_file(path.parent, content, mode) if content is not None else None
        )
        try:
            after = FileSnapshot.prepared(staged, content, mode)
            entry.check_parent(self.root)
            install_file(path, staged, entry.before)
            after.require(path)
            entry.after = after
        finally:
            if staged:
                staged.unlink(missing_ok=True)

    def list_snapshots(self) -> list[str]:
        if not self.store.exists():
            return []
        return sorted(p.name for p in self.store.iterdir() if p.is_dir())

    def drop(self, snapshot_id: str) -> None:
        target = self.record(snapshot_id).parent
        if target.exists():
            shutil.rmtree(target)

    def drop_all(self) -> None:
        store = checked_path(self.root, self.store)
        if store.exists():
            shutil.rmtree(store)
