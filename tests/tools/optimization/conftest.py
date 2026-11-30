"""Fixtures for optimizer tests that run without creating Git worktrees."""

from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp

import pytest

from cortex.core.execution_env import ExecutionEnvironment
from cortex.tools.optimization import propose_framework_optimization_worktree


@pytest.fixture
def plain_optimization_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise optimizer isolation and cleanup using a plain directory."""

    def create(project_root: Path, _env: ExecutionEnvironment) -> Path:
        cache = project_root / ".cortex" / ".cache" / "propose-optimization-worktrees"
        cache.mkdir(parents=True, exist_ok=True)
        return Path(mkdtemp(prefix="proposal-", dir=cache))

    def remove(_root: Path, directory: Path, _env: ExecutionEnvironment) -> None:
        rmtree(directory)

    monkeypatch.setattr(
        propose_framework_optimization_worktree, "create_worktree", create
    )
    monkeypatch.setattr(
        propose_framework_optimization_worktree, "remove_worktree", remove
    )
