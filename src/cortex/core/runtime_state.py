"""Project-local SQLite paths and one-way migration of legacy databases."""

# cspell:ignore LOCALAPPDATA

from __future__ import annotations

import logging
import os
import sqlite3
import sys
from enum import StrEnum
from pathlib import Path

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.runtime_state_git import git_metadata_directory, project_state_key
from cortex.core.runtime_state_migration import copy_database_once

logger = logging.getLogger(__name__)
SQLITE_SIDECAR_SUFFIXES = ("-journal", "-wal", "-shm")


class RuntimeDatabase(StrEnum):
    """Cortex's durable project runtime databases."""

    EXPERIENCE = "experience.db"
    TEMPORAL = "temporal.db"


def legacy_database_path(project_root: Path, database: RuntimeDatabase) -> Path:
    """Find the historical source without opening or creating it."""
    cortex = get_cortex_path(project_root, CortexResourceType.CORTEX_DIR)
    if database is RuntimeDatabase.EXPERIENCE:
        return cortex / "experience" / database.value
    return cortex / database.value


def _user_state_home() -> Path:
    xdg_state = os.environ.get("XDG_STATE_HOME")
    if xdg_state and Path(xdg_state).is_absolute():
        return Path(xdg_state)
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    if sys.platform == "win32":
        return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return Path.home() / ".local" / "state"


def _runtime_directory(root: Path) -> Path:
    git_directory = git_metadata_directory(root)
    if git_directory is not None:
        return git_directory / "cortex-runtime"
    state_home = _user_state_home().resolve()
    if git_metadata_directory(state_home) is not None:
        raise OSError("Cortex user state directory must be outside Git working trees")
    return state_home / "cortex" / "runtime" / project_state_key(root)


def _assert_safe_destination(path: Path, anchor: Path) -> None:
    for candidate in (
        path,
        *(path.with_name(path.name + suffix) for suffix in SQLITE_SIDECAR_SUFFIXES),
    ):
        if candidate.resolve() != candidate or (
            candidate.exists() and not candidate.is_file()
        ):
            raise OSError(f"Unsafe Cortex runtime database path: {candidate.name}")
    if not path.resolve().is_relative_to(anchor):
        raise OSError("Cortex runtime database escaped its state directory")


def runtime_database_location(project_root: Path, database: RuntimeDatabase) -> Path:
    """Resolve the new location without starting migration or touching the index."""
    root = project_root.resolve()
    directory = _runtime_directory(root)
    path = directory / database.value
    _assert_safe_destination(path, directory)
    return path


def _runtime_database_path(project_root: Path, database: RuntimeDatabase) -> Path:
    root = project_root.resolve()
    destination = runtime_database_location(root, database)
    if destination.exists():
        return destination
    source = legacy_database_path(root, database)
    if not source.exists() and not source.is_symlink():
        return destination
    if source.resolve() != source or not source.is_file():
        raise OSError(f"Unsafe legacy Cortex database path: {source.name}")
    copy_database_once(source, destination)
    return destination


def experience_db_path(project_root: Path) -> Path:
    """Resolve the experience database and import legacy data when possible."""
    return _runtime_database_path(project_root, RuntimeDatabase.EXPERIENCE)


def temporal_db_path(project_root: Path) -> Path:
    """Resolve the timeline database and import legacy data when possible."""
    return _runtime_database_path(project_root, RuntimeDatabase.TEMPORAL)


def migrate_legacy_runtime_state(project_root: Path) -> None:
    """Try both imports when opening a project, retrying a deferred import on use."""
    root = project_root.resolve()
    for database in RuntimeDatabase:
        if legacy_database_path(root, database).exists():
            try:
                _ = _runtime_database_path(root, database)
            except (OSError, sqlite3.Error) as exc:
                logger.warning(
                    "Cortex runtime migration deferred for %s: %s", database, exc
                )
