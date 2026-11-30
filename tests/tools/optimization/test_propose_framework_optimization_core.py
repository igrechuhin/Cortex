"""Integration tests for propose_framework_optimization_core."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from cortex.core.execution_env import (
    ExecutionEnvironment,
    ExecutionResult,
    LocalExecutionEnvironment,
)
from cortex.tools.optimization.propose_framework_optimization_core import (
    propose_framework_optimization_core,
)
from cortex.tools.optimization.propose_framework_optimization_models import (
    ProposedFileChange,
    ProposeFrameworkOptimizationRequest,
)

_VALID_MDC = "---\ndescription: Isolated worktree fix\n---\n\nBody.\n"


# cspell:ignore usefixtures
pytestmark = pytest.mark.usefixtures("plain_optimization_directory")


def _worktree_cache_dir(root: Path) -> Path:
    return root / ".cortex" / ".cache" / "propose-optimization-worktrees"


@pytest.mark.timeout(30)
def test_self_test_success_returns_diff_and_leaves_live_tree_untouched(
    tmp_path: Path,
) -> None:
    request = ProposeFrameworkOptimizationRequest(
        changes=[
            ProposedFileChange(
                relative_path=".cortex/rules/general/new-rule.mdc",
                new_content=_VALID_MDC,
            )
        ],
        rationale="Observed edge case in session X",
    )

    result = propose_framework_optimization_core(
        tmp_path, request, LocalExecutionEnvironment()
    )

    assert result.self_test_passed is True
    assert result.failure_reason is None
    assert "new-rule.mdc" in result.diff
    assert result.changed_paths == [".cortex/rules/general/new-rule.mdc"]
    assert not (tmp_path / ".cortex" / "rules").exists()
    cache_dir = _worktree_cache_dir(tmp_path)
    assert not cache_dir.exists() or not any(cache_dir.iterdir())


@pytest.mark.timeout(30)
def test_self_test_failure_leaves_no_orphaned_worktree(tmp_path: Path) -> None:
    request = ProposeFrameworkOptimizationRequest(
        changes=[
            ProposedFileChange(
                relative_path=".cortex/rules/general/bad-rule.mdc",
                new_content="no frontmatter here",
            )
        ],
        rationale="Observed edge case in session Y",
    )

    result = propose_framework_optimization_core(
        tmp_path, request, LocalExecutionEnvironment()
    )

    assert result.self_test_passed is False
    assert result.failure_reason is not None
    assert "missing YAML frontmatter" in result.failure_reason
    assert not (tmp_path / ".cortex" / "rules").exists()
    cache_dir = _worktree_cache_dir(tmp_path)
    assert not cache_dir.exists() or not any(cache_dir.iterdir())


@pytest.mark.timeout(30)
def test_path_traversal_rejected_before_worktree_created(tmp_path: Path) -> None:
    env = MagicMock(spec=ExecutionEnvironment)
    request = ProposeFrameworkOptimizationRequest(
        changes=[
            ProposedFileChange(
                relative_path="../../src/cortex/main.py", new_content="malicious"
            )
        ],
        rationale="attempted escape",
    )

    result = propose_framework_optimization_core(tmp_path, request, env)

    assert result.self_test_passed is False
    assert result.failure_reason is not None
    assert "path traversal rejected" in result.failure_reason
    env.execute.assert_not_called()


@pytest.mark.timeout(30)
def test_forced_exception_mid_run_still_tears_down_worktree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = ProposeFrameworkOptimizationRequest(
        changes=[
            ProposedFileChange(
                relative_path=".cortex/rules/general/new-rule.mdc",
                new_content=_VALID_MDC,
            )
        ],
        rationale="forced crash test",
    )

    from cortex.tools.optimization import propose_framework_optimization_core as module

    def _boom(_paths: list[Path]) -> str | None:
        raise RuntimeError("forced self-test crash")

    monkeypatch.setattr(module, "run_self_test", _boom)

    with pytest.raises(RuntimeError, match="forced self-test crash"):
        _ = propose_framework_optimization_core(
            tmp_path, request, LocalExecutionEnvironment()
        )

    cache_dir = _worktree_cache_dir(tmp_path)
    assert not cache_dir.exists() or not any(cache_dir.iterdir())


def test_execution_result_is_reused_from_core_module() -> None:
    """Sanity: propose module reuses ExecutionResult, no parallel result type."""
    assert ExecutionResult.__module__ == "cortex.core.execution_env"
