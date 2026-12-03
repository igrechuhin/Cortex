"""Git identity for storage outside Git's working tree and index."""

# cspell:ignore pathspecs

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path


def runtime_git(root: Path, *arguments: str) -> bytes:
    """Run Git against the requested project without inherited repository overrides."""
    environment = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    return subprocess.check_output(
        ["git", "--literal-pathspecs", "-c", "core.fsmonitor=false", *arguments],
        cwd=root,
        env={**environment, "GIT_OPTIONAL_LOCKS": "0"},
        stderr=subprocess.DEVNULL,
        timeout=10,
    )


def _git_working_tree(root: Path) -> Path | None:
    return next(
        (
            parent
            for parent in (root, *root.parents)
            if (parent / ".git").exists() or (parent / ".git").is_symlink()
        ),
        None,
    )


def _verified_git_metadata(owner: Path, marker: Path) -> Path:
    if (
        marker.is_dir()
        and (marker / "HEAD").is_file()
        and (marker / "objects").is_dir()
    ):
        return marker
    try:
        actual_root = runtime_git(owner, "rev-parse", "--show-toplevel")
        if Path(os.fsdecode(actual_root.removesuffix(b"\n"))).resolve() != owner:
            raise OSError("Git metadata belongs to a different working tree")
        output = runtime_git(owner, "rev-parse", "--absolute-git-dir")
        return Path(os.fsdecode(output.removesuffix(b"\n"))).resolve(strict=True)
    except (OSError, subprocess.SubprocessError) as exc:
        raise OSError(
            "Cannot verify the Git metadata directory for Cortex runtime state"
        ) from exc


def git_metadata_directory(root: Path) -> Path | None:
    """Resolve Git's actual metadata for a normal checkout or a Git file."""
    owner = _git_working_tree(root)
    if owner is None:
        return None
    marker = owner / ".git"
    if marker.is_symlink():
        raise OSError("Cortex runtime state does not follow Git metadata symlinks")
    metadata = _verified_git_metadata(owner, marker)
    if metadata != marker and metadata.is_relative_to(owner):
        raise OSError(
            "Git metadata for Cortex runtime state must be outside the working tree"
        )
    return (
        metadata
        if owner == root
        else metadata / "cortex-projects" / project_state_key(root)
    )


def project_state_key(root: Path) -> str:
    """Derive the storage namespace for a Cortex project nested in a checkout."""
    return hashlib.sha256(os.fsencode(root)).hexdigest()
