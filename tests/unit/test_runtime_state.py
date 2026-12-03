"""Verify isolated Cortex SQLite state and safe legacy import."""

# cspell:ignore autocheckpoint randomblob

from __future__ import annotations

import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from cortex.core.runtime_state import (
    RuntimeDatabase,
    legacy_database_path,
    runtime_database_location,
    temporal_db_path,
)
from cortex.core.runtime_state_migration import copy_database_once


def _git(root: Path, *arguments: str) -> bytes:
    return subprocess.check_output(["git", *arguments], cwd=root, timeout=10)


def _seed(path: Path, value: str, journal_mode: str = "DELETE") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as database:
        _ = database.execute(f"PRAGMA journal_mode={journal_mode}")
        _ = database.execute("CREATE TABLE data (value TEXT)")
        _ = database.execute("INSERT INTO data VALUES (?)", (value,))
        database.commit()


def _values(path: Path) -> list[tuple[str]]:
    with closing(sqlite3.connect(path)) as database:
        assert database.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        return database.execute("SELECT value FROM data").fetchall()


def test_git_metadata_owns_the_databases_and_sidecars(tmp_path: Path) -> None:
    _ = _git(tmp_path, "init", "-q")
    runtime = runtime_database_location(tmp_path, RuntimeDatabase.EXPERIENCE)
    assert runtime == tmp_path / ".git" / "cortex-runtime" / "experience.db"

    _seed(runtime, "local", "WAL")
    with closing(sqlite3.connect(runtime)) as writer:
        _ = writer.execute("INSERT INTO data VALUES ('only on this machine')")
        assert runtime.with_name(runtime.name + "-wal").exists()
        assert not _git(tmp_path, "status", "--porcelain", "--untracked-files=all")
        assert not _git(tmp_path, "add", "--dry-run", "--all")


def test_non_git_state_is_project_scoped_and_outside_the_project(
    tmp_path: Path,
) -> None:
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    first_database = temporal_db_path(first)
    second_database = temporal_db_path(second)
    _seed(first_database, "first")
    _seed(second_database, "second")
    assert not first_database.is_relative_to(first)
    assert not second_database.is_relative_to(second)
    assert _values(first_database) == [("first",)]
    assert _values(second_database) == [("second",)]
    assert not list(first.iterdir())
    assert not list(second.iterdir())


@pytest.mark.parametrize("journal_mode", ["DELETE", "WAL"])
def test_cold_legacy_import_preserves_source_bytes_and_is_idempotent(
    tmp_path: Path, journal_mode: str
) -> None:
    legacy = legacy_database_path(tmp_path, RuntimeDatabase.TEMPORAL)
    _seed(legacy, "legacy", journal_mode)
    before = legacy.read_bytes()

    target = temporal_db_path(tmp_path)
    assert _values(target) == [("legacy",)]
    with closing(sqlite3.connect(target)) as database:
        _ = database.execute("INSERT INTO data VALUES ('after upgrade')")
        database.commit()

    assert temporal_db_path(tmp_path) == target
    assert _values(target) == [("legacy",), ("after upgrade",)]
    assert legacy.read_bytes() == before
    assert list(legacy.parent.iterdir()) == [legacy]


def test_active_wal_writer_defers_and_committed_wal_is_then_preserved(
    tmp_path: Path,
) -> None:
    old = tmp_path / "legacy.db"
    new = tmp_path / "local" / "runtime.db"
    _seed(old, "before writer", "WAL")

    with closing(sqlite3.connect(old)) as writer:
        _ = writer.execute("PRAGMA wal_autocheckpoint=0")
        _ = writer.execute("INSERT INTO data VALUES ('committed in WAL')")
        writer.commit()
        _ = writer.execute("INSERT INTO data VALUES ('uncommitted')")
        with pytest.raises(sqlite3.OperationalError):
            copy_database_once(old, new)
        assert not new.exists()
        writer.rollback()
        original = old.read_bytes()
        old_wal = old.with_name(old.name + "-wal")
        original_wal = old_wal.read_bytes()

        copy_database_once(old, new)
        assert _values(new) == [("before writer",), ("committed in WAL",)]
        assert old.read_bytes() == original
        assert old_wal.read_bytes() == original_wal


def test_existing_local_store_wins_without_overwriting_either_database(
    tmp_path: Path,
) -> None:
    old = legacy_database_path(tmp_path, RuntimeDatabase.TEMPORAL)
    new = runtime_database_location(tmp_path, RuntimeDatabase.TEMPORAL)
    _seed(old, "legacy")
    _seed(new, "local")
    assert temporal_db_path(tmp_path) == new
    assert _values(old) == [("legacy",)]
    assert _values(new) == [("local",)]


def test_refuses_legacy_symlink_instead_of_importing_another_project(
    tmp_path: Path,
) -> None:
    old = legacy_database_path(tmp_path, RuntimeDatabase.TEMPORAL)
    other = tmp_path / "other.db"
    _seed(other, "other")
    old.parent.mkdir()
    old.symlink_to(other)

    with pytest.raises(OSError, match="Unsafe legacy"):
        _ = temporal_db_path(tmp_path)
    assert _values(other) == [("other",)]


def test_hot_rollback_recovers_only_the_local_copy(tmp_path: Path) -> None:
    legacy = legacy_database_path(tmp_path, RuntimeDatabase.TEMPORAL)
    _seed(legacy, "committed")
    # AI: Let SQLite flush transaction pages, then exit before it can roll back.
    crash = """
import os, sqlite3, sys
db = sqlite3.connect(sys.argv[1])
db.execute("PRAGMA cache_size=1")
db.execute("BEGIN IMMEDIATE")
db.execute("UPDATE data SET value = hex(randomblob(45000))")
os._exit(0)
"""
    _ = subprocess.run(
        [sys.executable, "-c", crash, str(legacy)], check=True, timeout=10
    )
    journal = legacy.with_name(legacy.name + "-journal")
    before = (legacy.read_bytes(), journal.read_bytes())

    assert _values(temporal_db_path(tmp_path)) == [("committed",)]
    assert (legacy.read_bytes(), journal.read_bytes()) == before
