"""Read the working inputs for a scoped Fix run without changing Git state."""

# cspell:ignore gitmodules

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel


class FixScope(StrEnum):
    """A scope proven by the working files."""

    MARKDOWN = "markdown_only"
    SOURCE = "source_changed"
    MIXED = "mixed"


class FixInputs(BaseModel):
    """A complete snapshot for verifying an effective repair."""

    fingerprint: str
    change_scope: FixScope
    dirty_submodules: tuple[str, ...] = ()


class _Tree(BaseModel):
    fingerprint: str
    changed: tuple[str, ...]
    dirty_submodules: tuple[str, ...] = ()


# AI: A diagnostic request can update these two files even during read-only work.
_TELEMETRY = (":(exclude).cortex/memory-bank/log.md", ":(exclude).cortex/temporal.db")


def _git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(
        ["git", "--no-optional-locks", *args],
        cwd=root,
        stderr=subprocess.PIPE,
        timeout=30,
    )


def _changed_paths(root: Path) -> tuple[str, ...]:
    status = _git(
        root,
        "status",
        "--porcelain=v1",
        "-z",
        "--no-renames",
        "--untracked-files=all",
        "--ignore-submodules=dirty",
        "--",
        *_TELEMETRY,
    )
    # BELIEF: Git porcelain v1 with NUL framing prefixes each path with two status bytes and a space.
    return tuple(
        sorted(os.fsdecode(entry[3:]) for entry in status.split(b"\0") if entry)
    )


def _submodules(root: Path) -> tuple[Path, ...]:
    if not (root / ".gitmodules").is_file():
        return ()
    index = _git(root, "ls-files", "--stage", "-z")
    # BELIEF: Each index row has a mode followed by identity/stage, then a tab and path.
    candidates = (
        root / os.fsdecode(row.split(b"\t", 1)[1])
        for row in index.split(b"\0")
        if row.startswith(b"160000 ") and b"\t" in row
    )
    return tuple(
        path
        for path in dict.fromkeys(candidates)
        if not path.is_symlink() and (path / ".git").exists()
    )


def _fingerprint(path: Path) -> bytes:
    try:
        info = path.lstat()
    except FileNotFoundError:
        return b"deleted"
    mode = str(info.st_mode).encode()
    if stat.S_ISLNK(info.st_mode):
        return mode + os.fsencode(os.readlink(path))
    if stat.S_ISREG(info.st_mode):
        with path.open("rb") as stream:
            return mode + hashlib.file_digest(stream, "sha256").digest()
    if (path / ".git").exists():
        return mode + _git(path, "rev-parse", "HEAD")
    return mode


def _head(root: Path) -> bytes:
    try:
        return _git(root, "rev-parse", "--verify", "--quiet", "HEAD").strip()
    except subprocess.CalledProcessError as exc:
        if exc.returncode != 1:
            raise
        return b"unborn"


def _working_tree(root: Path) -> _Tree:
    digest = hashlib.sha256(_head(root))
    changed = list(_changed_paths(root))
    dirty: list[str] = []
    for name in changed:
        digest.update(os.fsencode(name) + b"\0" + _fingerprint(root / name))
    for child in _submodules(root):
        nested = _working_tree(child)
        if nested.changed:
            prefix = child.relative_to(root).as_posix()
            dirty.extend(f"{prefix}/{name}" for name in nested.dirty_submodules)
            dirty.append(prefix)
            changed.extend(f"{prefix}/{name}" for name in nested.changed)
            digest.update(os.fsencode(prefix) + b"\0" + nested.fingerprint.encode())
    return _Tree(
        fingerprint=digest.hexdigest(),
        changed=tuple(changed),
        dirty_submodules=tuple(dirty),
    )


def _scope(paths: tuple[str, ...]) -> FixScope:
    markdown = sum(Path(path).suffix.lower() in {".md", ".mdc"} for path in paths)
    if paths and markdown == len(paths):
        return FixScope.MARKDOWN
    return FixScope.MIXED if markdown else FixScope.SOURCE


def capture_fix_inputs(root: Path) -> FixInputs:
    """Fingerprint the changed paths and their content, including dirty submodules."""
    tree = _working_tree(root)
    return FixInputs(
        fingerprint=tree.fingerprint,
        change_scope=_scope(tree.changed),
        dirty_submodules=tree.dirty_submodules,
    )
