"""Verify the trusted documentation scope against real staged Git trees."""

import subprocess
from pathlib import Path

import pytest

from cortex.tools.execution.pre_commit_documentation import documentation_commit_paths
from cortex.tools.execution.pre_commit_final_tree import (
    StagedCandidate,
    capture_staged_candidate,
)


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", *args], cwd=root, encoding="utf-8", timeout=10
    ).strip()


@pytest.mark.parametrize(
    ("path", "kind"),
    [
        (".cortex/plans/ordinary-plan.md", "document"),
        (".cortex/plans/ordinary-plan.md", "exec"),
        (".cortex/plans/ordinary-plan.md", "script"),
        (".cortex/plans/ordinary-plan.md", "symlink"),
        (".cortex/plans/ordinary-plan.md", "gitlink"),
        (".cortex/plans/ordinary-plan.md", "removed"),
        (".cortex/config/test-runner.md", "ambiguous"),
        (".cortex/wiki/sources/archive.md", "ambiguous"),
        (".github/workflows/runnable.md", "ambiguous"),
        ("Tests/Fixtures/fixture.md", "ambiguous"),
        ("Sources/Resources/input.md", "ambiguous"),
    ],
)
def test_only_trusted_regular_docs_qualify(
    tmp_path: Path, path: str, kind: str
) -> None:
    root = tmp_path.resolve()
    _baseline(root, path, kind)
    candidate = _stage_candidate(root, path, kind)
    assert documentation_commit_paths(root, candidate) == (
        (path,) if kind == "document" else ()
    )


def _baseline(root: Path, path: str, kind: str) -> None:
    _ = _git(root, "init", "--quiet")
    file = root / path
    file.parent.mkdir(parents=True)
    placeholder = root / ".gitignore"
    _ = placeholder.write_text("# Baseline\n")
    _ = _git(root, "add", ".gitignore")
    if kind == "removed":
        _ = file.write_text("# Original plan\n")
        _ = _git(root, "add", path)
    _ = _git(
        root,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "-c",
        "commit.gpgSign=false",
        "commit",
        "-qm",
        "Baseline",
    )


def _stage_candidate(root: Path, path: str, kind: str) -> StagedCandidate:
    if kind == "gitlink":
        # cspell:words cacheinfo
        head = _git(root, "rev-parse", "HEAD")
        _ = _git(root, "update-index", "--add", "--cacheinfo", f"160000,{head},{path}")
        return StagedCandidate(
            root=str(root),
            head=head,
            tree=_git(root, "write-tree"),
            index_hash="0" * 64,
        )
    _stage_path(root, path, kind)
    return capture_staged_candidate(root)


def _stage_path(root: Path, path: str, kind: str) -> None:
    file = root / path
    if kind == "removed":
        file.unlink()
    elif kind == "symlink":
        file.symlink_to(root / ".gitignore")
    elif kind == "script":
        _ = file.write_text("#!/bin/sh\nexit 0\n")
    else:
        _ = file.write_text("# Ordinary plan\n")
        if kind == "exec":
            file.chmod(0o755)
    _ = _git(root, "add", path)
