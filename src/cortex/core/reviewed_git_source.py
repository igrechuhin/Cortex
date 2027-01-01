"""Read bounded, unchanged project content from an explicitly reviewed Git revision."""

from __future__ import annotations

import subprocess
from pathlib import Path, PurePosixPath

_MAX_SOURCE_BYTES = 2 * 1024 * 1024


class ReviewedSourceUnavailable(ValueError):
    """A local source is not a reviewed, readable Git document."""


def read_git(root: Path, *args: str) -> bytes:
    """Read a bounded Git command result or report an unavailable source."""
    try:
        return subprocess.run(
            ["git", *args], cwd=root, capture_output=True, check=True, timeout=5
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ReviewedSourceUnavailable("Git source unavailable") from exc


def read_reviewed_bytes(root: Path, revision: str, relative: str) -> bytes:
    """Return exact committed bytes only when the working file matches them."""
    if PurePosixPath(relative).is_absolute() or ".." in PurePosixPath(relative).parts:
        raise ReviewedSourceUnavailable("source escaped project")
    path = root / relative
    try:
        if path.resolve() != path or not path.is_file():
            raise ReviewedSourceUnavailable(
                "source missing or not a regular project file"
            )
        if path.stat().st_size > _MAX_SOURCE_BYTES:
            raise ReviewedSourceUnavailable("source too large")
        actual = path.read_bytes()
    except (OSError, RuntimeError) as exc:
        raise ReviewedSourceUnavailable("source unreadable") from exc
    spec = f"{revision}:{relative}"
    if int(read_git(root, "cat-file", "-s", spec)) > _MAX_SOURCE_BYTES:
        raise ReviewedSourceUnavailable("reviewed source too large")
    reviewed = read_git(root, "show", spec)
    if actual != reviewed:
        raise ReviewedSourceUnavailable("source differs from reviewed Git revision")
    return reviewed


def reviewed_revision(project_root: Path) -> str:
    """Pin a project to its exact canonical Git root and HEAD revision."""
    root = project_root.resolve()
    git_root = Path(
        read_git(root, "rev-parse", "--show-toplevel").decode().strip()
    ).resolve()
    if git_root != root:
        raise ReviewedSourceUnavailable("project is not the Git root")
    return read_git(root, "rev-parse", "HEAD").decode("ascii").strip()
