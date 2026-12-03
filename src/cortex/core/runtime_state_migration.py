"""Create a consistent local SQLite copy while leaving the legacy store in place."""

# cspell:ignore errorcode

from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path


def _file_state(path: Path) -> tuple[int, int, int, int, int] | None:
    try:
        stat = path.stat(follow_symlinks=False)
    except FileNotFoundError:
        return None
    return (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)


def _lock_timeout(status: int, _remaining: int, _total: int) -> None:
    if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        raise sqlite3.OperationalError("Legacy SQLite database is busy")


def _backup(reader_uri: str, destination: Path) -> None:
    with closing(sqlite3.connect(reader_uri, uri=True, timeout=0)) as reader:
        with closing(sqlite3.connect(destination, timeout=0)) as output:
            reader.backup(output, progress=_lock_timeout)
            if output.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise sqlite3.DatabaseError(
                    "Local SQLite backup failed integrity validation"
                )


def _cold_wal(source: Path, wal: Path, shared_memory: Path) -> bool:
    with source.open("rb") as handle:
        uses_wal = handle.read(20)[18:20] == b"\x02\x02"
    return uses_wal and not wal.exists() and not shared_memory.exists()


def _copy_cold_wal(source: Path, destination: Path, wal: Path, shm: Path) -> None:
    # AI: Opening a cold WAL database normally creates sidecars beside its legacy
    # path. Immutable mode is safe here only while the file-state witness matches.
    files = (source, wal, shm)
    before = tuple(_file_state(path) for path in files)
    if before[1:] != (None, None):
        raise sqlite3.OperationalError("Legacy SQLite database became active")
    _backup(source.as_uri() + "?mode=ro&immutable=1", destination)
    if tuple(_file_state(path) for path in files) != before:
        raise sqlite3.OperationalError(
            "Legacy SQLite database changed during migration"
        )


def _requires_rollback_recovery(source: Path) -> bool:
    try:
        with closing(
            sqlite3.connect(source.as_uri() + "?mode=ro", uri=True, timeout=0)
        ) as reader:
            _ = reader.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()
    except sqlite3.OperationalError as exc:
        if exc.sqlite_errorcode != sqlite3.SQLITE_READONLY_ROLLBACK:
            raise
        return True
    return False


def _recover_rollback_copy(source: Path, destination: Path, journal: Path) -> None:
    # AI: SQLite reports a hot journal only without a reserved source writer.
    # Recover it on a private copy so restoration cannot change legacy bytes.
    before = (_file_state(source), _file_state(journal))
    if not _requires_rollback_recovery(source):
        raise sqlite3.OperationalError(
            "Legacy rollback journal changed during migration"
        )
    _ = shutil.copyfile(source, destination)
    _ = shutil.copyfile(journal, destination.with_name(destination.name + "-journal"))
    if before != (_file_state(source), _file_state(journal)):
        raise sqlite3.OperationalError(
            "Legacy rollback journal changed during migration"
        )
    with closing(sqlite3.connect(destination, timeout=0)) as recovered:
        if recovered.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            raise sqlite3.DatabaseError(
                "Local SQLite recovery failed integrity validation"
            )


def _snapshot(source: Path, destination: Path) -> None:
    wal = source.with_name(source.name + "-wal")
    shm = source.with_name(source.name + "-shm")
    journal = source.with_name(source.name + "-journal")
    if any(path.is_symlink() for path in (wal, shm, journal)):
        raise OSError("Unsafe sidecar beside legacy Cortex database")
    if journal.exists() and _requires_rollback_recovery(source):
        _recover_rollback_copy(source, destination, journal)
        return
    if _cold_wal(source, wal, shm):
        _copy_cold_wal(source, destination, wal, shm)
        return
    with closing(
        sqlite3.connect(source.as_uri() + "?mode=rw", uri=True, timeout=0)
    ) as guard:
        # AI: Reserve the writer slot while a second connection backs up the
        # committed view. Never checkpoint committed WAL data into the legacy file.
        _ = guard.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
        _ = guard.execute("BEGIN IMMEDIATE")
        try:
            _backup(source.as_uri() + "?mode=ro", destination)
        finally:
            guard.rollback()


def copy_database_once(source: Path, destination: Path) -> None:
    """Publish an integrity-checked snapshot once, with no replacement on conflict."""
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix="sqlite-migration-", dir=destination.parent
    ) as directory:
        staging = Path(directory) / destination.name
        _snapshot(source, staging)
        with staging.open("rb") as handle:
            os.fsync(handle.fileno())
        try:
            os.link(staging, destination)
        except FileExistsError:
            # Another Cortex process won publication. Preserve its database.
            if destination.is_symlink() or not destination.is_file():
                raise
