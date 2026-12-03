"""Opt-in Git index cleanup for the former Cortex database paths."""

from __future__ import annotations

import asyncio
import os
import sqlite3
import subprocess
from enum import StrEnum
from pathlib import Path

from cortex.core.context_logging import MCPContext
from cortex.core.exceptions import FileLockTimeoutError
from cortex.core.file_system import FileSystemManager
from cortex.core.models import OperationStatus
from cortex.core.runtime_state import (
    SQLITE_SIDECAR_SUFFIXES,
    RuntimeDatabase,
    experience_db_path,
    legacy_database_path,
    temporal_db_path,
)
from cortex.core.runtime_state_git import git_metadata_directory, runtime_git
from cortex.core.usage_context import get_or_resolve_project_root
from cortex.tools.models_base import StrictBaseModel


class RuntimeStateOperation(StrEnum):
    STATUS = "runtime_state_status"
    UNTRACK = "runtime_state_untrack"


class RuntimeStateCleanupResult(StrictBaseModel):
    status: OperationStatus = OperationStatus.SUCCESS
    operation: RuntimeStateOperation
    project_root: str
    tracked_legacy_paths: list[str] = []
    staged_deletions: list[str] = []
    error: str | None = None


def _legacy_paths(root: Path) -> tuple[str, ...]:
    return tuple(
        legacy_database_path(root, database).relative_to(root).as_posix() + suffix
        for database in RuntimeDatabase
        for suffix in ("", *SQLITE_SIDECAR_SUFFIXES)
    )


def _tracked_paths(root: Path, paths: tuple[str, ...]) -> list[str]:
    output = runtime_git(root, "ls-files", "--cached", "-z", "--", *paths)
    return sorted({os.fsdecode(path) for path in output.split(b"\0") if path})


def _cleanup_exclude_path(root: Path) -> Path:
    metadata = git_metadata_directory(root)
    if metadata is None:
        raise ValueError("Runtime cleanup requires a Git working tree")
    exclude_path = runtime_git(
        root, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude"
    )
    exclude = Path(os.fsdecode(exclude_path.rstrip(b"\n")))
    if exclude.resolve() != exclude or not exclude.is_relative_to(metadata):
        raise ValueError("Runtime cleanup requires repository-local Git exclusions")
    if exclude.exists() and (not exclude.is_file() or exclude.stat().st_nlink != 1):
        raise ValueError("Git exclusions must be an ordinary file")
    return exclude


def _append_exclusions(exclude: Path, paths: tuple[str, ...]) -> None:
    # AI: Preserve all existing patterns. Touch only literal legacy database paths.
    previous = exclude.read_bytes() if exclude.exists() else b""
    patterns = [os.fsencode("/" + path) for path in paths]
    missing = [pattern for pattern in patterns if pattern not in previous.splitlines()]
    if missing:
        exclude.parent.mkdir(parents=True, exist_ok=True)
        separator = b"" if not previous or previous.endswith(b"\n") else b"\n"
        with exclude.open("ab") as handle:
            _ = handle.write(separator + b"\n".join(missing) + b"\n")


def _stage_legacy_cleanup(
    root: Path, exclude: Path, paths: tuple[str, ...]
) -> list[str]:
    tracked = _tracked_paths(root, paths)
    if not tracked and not any((root / path).exists() for path in paths):
        return []
    for opener, database in (
        (experience_db_path, RuntimeDatabase.EXPERIENCE),
        (temporal_db_path, RuntimeDatabase.TEMPORAL),
    ):
        source = legacy_database_path(root, database)
        if source.exists() and not opener(root).is_file():
            raise ValueError(
                f"Legacy runtime database has no local copy: {source.name}"
            )
    if tracked:
        # AI: Git refuses to discard a staged-only version. Never pass --force.
        _ = runtime_git(root, "rm", "--cached", "--dry-run", "--quiet", "--", *tracked)
    _append_exclusions(exclude, paths)
    if tracked:
        _ = runtime_git(root, "rm", "--cached", "--quiet", "--", *tracked)
    return tracked


def _require_exact_git_root(root: Path) -> None:
    working_tree = runtime_git(root, "rev-parse", "--show-toplevel")
    if Path(os.fsdecode(working_tree.rstrip(b"\n"))).resolve() != root:
        raise ValueError("Runtime cleanup requires the exact Git project root")


async def _run_cleanup(
    root: Path, operation: RuntimeStateOperation, result: RuntimeStateCleanupResult
) -> None:
    await asyncio.to_thread(_require_exact_git_root, root)
    paths = _legacy_paths(root)
    result.tracked_legacy_paths = await asyncio.to_thread(_tracked_paths, root, paths)
    if operation is RuntimeStateOperation.STATUS:
        return
    exclude = await asyncio.to_thread(_cleanup_exclude_path, root)
    manager = FileSystemManager(root)
    lock = exclude.with_name("cortex-runtime-exclusions.lock")
    await manager.acquire_lock(lock)
    try:
        result.staged_deletions = await asyncio.to_thread(
            _stage_legacy_cleanup, root, exclude, paths
        )
    finally:
        await manager.release_lock(lock)


async def runtime_state_cleanup(
    operation: RuntimeStateOperation, ctx: MCPContext | None
) -> str:
    """Report tracked legacy paths or stage only their explicitly requested removal."""
    root = (await get_or_resolve_project_root(ctx)).resolve()
    result = RuntimeStateCleanupResult(operation=operation, project_root=str(root))
    try:
        await _run_cleanup(root, operation, result)
    except (
        OSError,
        sqlite3.Error,
        ValueError,
        subprocess.SubprocessError,
        FileLockTimeoutError,
    ) as exc:
        result.status = OperationStatus.ERROR
        result.error = str(exc)
    return result.model_dump_json()
