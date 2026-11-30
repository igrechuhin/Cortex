"""Commit-preflight checkpoint tests use only disposable Git repositories."""

import json
import os
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from cortex.core.models import GitCommandResult, OperationStatus
from cortex.tools.session.dispatcher import session
from cortex.tools.session.git_checkpoint import (
    GitCheckpointResult,
    GitCheckpointState,
    create_git_checkpoint,
)
from cortex.tools.session.start_tools import git_worktree_environment, run_git_command
from tests.helpers.tool_call_helpers import get_tool_fn


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=root,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        check=True,
        capture_output=True,
        text=True,
        timeout=5,
    ).stdout


@pytest.fixture
def repository(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Isolate identities/configuration and require an existing HEAD."""
    for name in tuple(os.environ):
        if name.startswith("GIT_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")  # cspell:ignore NOSYSTEM
    root = tmp_path / "repository with spaces"
    root.mkdir()
    _ = _git(root, "init")
    _ = _git(root, "config", "user.name", "Checkpoint Test")
    _ = _git(root, "config", "user.email", "checkpoint@example.invalid")
    _ = (root / "tracked.txt").write_text("original\n")
    _ = _git(root, "add", "tracked.txt")
    _ = _git(root, "commit", "-m", "initial")
    return root


def _index_bytes(root: Path) -> bytes:
    index = _git(root, "rev-parse", "--path-format=absolute", "--git-path", "index")
    return Path(index.strip()).read_bytes()


def _dirty(root: Path) -> None:
    _ = (root / "tracked.txt").write_text("staged\n")
    _ = _git(root, "add", "tracked.txt")
    _ = (root / "tracked.txt").write_text("unstaged\n")


def _assert_snapshot_contents(root: Path, result: GitCheckpointResult) -> None:
    assert result.snapshot_ref is not None
    assert result.snapshot_ref.startswith("refs/cortex/checkpoints/")
    assert (
        _git(root, "rev-parse", result.snapshot_ref).strip() == result.snapshot_commit
    )
    assert _git(root, "show", f"{result.snapshot_ref}:tracked.txt") == "unstaged\n"
    assert _git(root, "show", f"{result.snapshot_ref}^2:tracked.txt") == "staged\n"
    assert _git(root, "rev-parse", f"{result.snapshot_ref}^1").strip() == result.head
    assert _git(root, "rev-parse", "HEAD").strip() == result.head


@pytest.mark.asyncio
async def test_checkpoint_preserves_index_worktree_and_existing_stash(
    repository: Path,
) -> None:
    root = repository
    _ = (root / "tracked.txt").write_text("existing user stash\n")
    _ = _git(root, "stash", "push", "-m", "user-owned")
    stash = _git(root, "rev-parse", "refs/stash")
    _dirty(root)
    _ = (root / "untracked.txt").write_bytes(b"untracked\x00content")
    index, staged, unstaged = (
        _index_bytes(root),
        _git(root, "diff", "--cached", "--binary"),
        _git(root, "diff", "--binary"),
    )
    result = await create_git_checkpoint(root)
    assert result.status == OperationStatus.SUCCESS
    assert result.state == GitCheckpointState.CREATED
    assert result.worktree_clean is False
    _assert_snapshot_contents(root, result)
    assert _index_bytes(root) == index
    assert _git(root, "diff", "--cached", "--binary") == staged
    assert _git(root, "diff", "--binary") == unstaged
    assert _git(root, "rev-parse", "refs/stash") == stash
    assert (root / "untracked.txt").read_bytes() == b"untracked\x00content"


@pytest.mark.asyncio
async def test_clean_checkpoint_creates_no_ref(repository: Path) -> None:
    index = _index_bytes(repository)
    result = await create_git_checkpoint(repository)
    assert result.status == OperationStatus.SUCCESS
    assert result.state == GitCheckpointState.CLEAN
    assert result.worktree_clean is True
    assert result.head == _git(repository, "rev-parse", "HEAD").strip()
    assert result.snapshot_ref is None
    assert result.snapshot_commit is None
    assert _git(repository, "for-each-ref", "refs/cortex/checkpoints/") == ""
    assert _index_bytes(repository) == index


@pytest.mark.asyncio
async def test_untracked_only_is_not_clean_or_captured(repository: Path) -> None:
    _ = (repository / "untracked.txt").write_text("keep me")
    index = _index_bytes(repository)
    result = await create_git_checkpoint(repository)
    assert result.status == OperationStatus.ERROR
    assert result.state == GitCheckpointState.ERROR
    assert result.worktree_clean is False
    assert result.snapshot_ref is None
    assert result.error is not None and "Untracked files" in result.error
    assert _index_bytes(repository) == index
    assert (repository / "untracked.txt").read_text() == "keep me"
    assert _git(repository, "for-each-ref", "refs/cortex/checkpoints/") == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["stash", "update-ref"])
async def test_git_errors_never_fall_back_to_head(
    repository: Path, failure: str
) -> None:
    _dirty(repository)
    index = _index_bytes(repository)

    async def fail_command(
        cmd: list[str],
        cwd: Path | None = None,
        timeout: float = 5.0,
        *,
        env: dict[str, str] | None = None,
    ) -> GitCommandResult:
        if cmd[1] == failure:
            return GitCommandResult(
                success=False,
                stdout="",
                stderr="beyond a symbolic link",
                returncode=1,
                error=None,
            )
        return await run_git_command(cmd, cwd, timeout, env=env)

    with patch("cortex.tools.session.git_checkpoint.run_git_command", fail_command):
        result = await create_git_checkpoint(repository)
    assert result.status == OperationStatus.ERROR
    assert result.state == GitCheckpointState.ERROR
    assert result.snapshot_ref is None
    assert result.error is not None and "beyond a symbolic link" in result.error
    assert (result.attempted_ref is not None) == (failure == "update-ref")
    assert _index_bytes(repository) == index
    assert (repository / "tracked.txt").read_text() == "unstaged\n"
    assert _git(repository, "for-each-ref", "refs/cortex/checkpoints/") == ""


@pytest.mark.asyncio
async def test_non_repository_reports_error(tmp_path: Path) -> None:
    result = await create_git_checkpoint(tmp_path)
    assert result.status == OperationStatus.ERROR
    assert result.state == GitCheckpointState.ERROR
    assert result.worktree_clean is None
    assert result.snapshot_ref is None
    assert result.error is not None


@pytest.mark.asyncio
async def test_unborn_head_reports_error(repository: Path) -> None:
    _ = _git(repository, "checkout", "--orphan", "unborn")
    result = await create_git_checkpoint(repository)
    assert result.status == OperationStatus.ERROR
    assert result.head is None
    assert result.snapshot_ref is None
    assert result.error is not None and "rev-parse" in result.error


@pytest.mark.asyncio
async def test_nested_project_root_is_refused(repository: Path) -> None:
    nested = repository / "nested"
    nested.mkdir()
    result = await create_git_checkpoint(nested)
    assert result.status == OperationStatus.ERROR
    assert result.error == "Resolved project root is not the Git worktree root"
    assert result.snapshot_ref is None


@pytest.mark.asyncio
async def test_checkpoint_preserves_distinct_index_and_uses_repository_ref(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    original_index = _index_bytes(repository)
    selected_index = tmp_path / "selected-index"
    with monkeypatch.context() as setup:
        setup.setenv("GIT_INDEX_FILE", str(selected_index))
        _ = _git(repository, "read-tree", "HEAD")
        _dirty(repository)
    staged_index = selected_index.read_bytes()
    environment = {
        **git_worktree_environment(),
        "GIT_INDEX_FILE": str(selected_index),
    }

    with patch(
        "cortex.tools.session.git_checkpoint.git_worktree_environment",
        return_value=environment,
    ):
        result = await create_git_checkpoint(repository)

    assert result.status == OperationStatus.SUCCESS
    assert result.project_root == str(repository.resolve())
    _assert_snapshot_contents(repository, result)
    assert _git(repository, "for-each-ref", "refs/stash") == ""
    assert _index_bytes(repository) == original_index
    assert selected_index.read_bytes() == staged_index
    assert (repository / "tracked.txt").read_text() == "unstaged\n"


@pytest.mark.asyncio
async def test_explicit_session_operation_uses_context_root(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _dirty(repository)
    monkeypatch.chdir(tmp_path)
    with patch(
        "cortex.tools.session.git_checkpoint.get_or_resolve_project_root",
        new=AsyncMock(return_value=repository),
    ) as resolve:
        raw_result = await get_tool_fn(session)(operation="checkpoint", ctx=None)
        assert isinstance(raw_result, str)
        result = json.loads(raw_result)
    resolve.assert_awaited_once_with(None)
    assert result["state"] == "created"
    assert result["project_root"] == str(repository.resolve())


@pytest.mark.asyncio
async def test_inherited_git_redirection_does_not_replace_index(
    repository: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _dirty(repository)
    redirected_index = tmp_path / "foreign-index"
    _ = redirected_index.write_bytes(b"leave untouched")
    monkeypatch.setenv("GIT_INDEX_FILE", str(redirected_index))
    monkeypatch.setenv("GIT_DIR", str(tmp_path / "not-a-repository"))
    result = await create_git_checkpoint(repository)
    assert result.state == GitCheckpointState.CREATED
    assert redirected_index.read_bytes() == b"leave untouched"


@pytest.mark.asyncio
async def test_subprocess_timeout_is_error_with_bounded_argv_execution(
    repository: Path,
) -> None:
    process = MagicMock()
    process.returncode = None
    process.communicate = AsyncMock(side_effect=TimeoutError)
    process.wait = AsyncMock(return_value=1)
    with patch(
        "cortex.tools.session.start_tools.asyncio.create_subprocess_exec",
        new=AsyncMock(return_value=process),
    ) as execute:
        result = await create_git_checkpoint(repository)
    assert result.state == GitCheckpointState.ERROR
    assert result.snapshot_ref is None
    assert result.error is not None and "timed out after 5.0s" in result.error
    assert execute.await_args is not None
    assert execute.await_args.args == ("git", "rev-parse", "--show-toplevel")
    assert execute.await_args.kwargs["cwd"] == str(repository.resolve())
    assert "shell" not in execute.await_args.kwargs
    process.kill.assert_called_once()
    process.wait.assert_awaited_once()


def _submodule_commits(root: Path) -> tuple[Path, list[str]]:
    child = root / "module with spaces"
    child.mkdir()
    _ = _git(child, "init")
    _ = _git(child, "config", "user.name", "Checkpoint Test")
    _ = _git(child, "config", "user.email", "checkpoint@example.invalid")
    commits: list[str] = []
    for value in ("original", "staged", "unstaged"):
        _ = (child / "child.txt").write_text(value)
        _ = _git(child, "add", "child.txt")
        _ = _git(child, "commit", "-m", value)
        commits.append(_git(child, "rev-parse", "HEAD").strip())
    _ = _git(child, "checkout", commits[0])
    _ = _git(root, "add", "--", child.name)
    _ = _git(root, "commit", "-m", "track gitlink")
    return child, commits


def _assert_gitlink_snapshot(
    root: Path, result: GitCheckpointResult, index_target: str, worktree_target: str
) -> None:
    assert result.state == GitCheckpointState.CREATED
    assert result.snapshot_ref is not None
    target = f"{result.snapshot_ref}:module with spaces"
    staged = f"{result.snapshot_ref}^2:module with spaces"
    assert _git(root, "rev-parse", target).strip() == worktree_target
    assert _git(root, "rev-parse", staged).strip() == index_target
    assert _git(root, "rev-parse", f"{result.snapshot_ref}^1").strip() == result.head


@pytest.mark.asyncio
@pytest.mark.parametrize("staged", [True, False])
@pytest.mark.parametrize("mixed", [True, False])
async def test_gitlink_checkpoint_preserves_both_targets(
    repository: Path, staged: bool, mixed: bool
) -> None:
    child, commits = _submodule_commits(repository)
    if staged:
        _ = _git(child, "checkout", commits[1])
        _ = _git(repository, "add", "--", child.name)
    _ = _git(child, "checkout", commits[2])
    _ = (child / "child.txt").write_text("unsaved child contents")
    if mixed:
        _dirty(repository)
    index = _index_bytes(repository)
    staged_diff = _git(repository, "diff", "--cached", "--binary")
    unstaged_diff = _git(repository, "diff", "--binary")
    result = await create_git_checkpoint(repository)
    _assert_gitlink_snapshot(
        repository, result, commits[1 if staged else 0], commits[2]
    )
    assert _index_bytes(repository) == index
    assert _git(repository, "diff", "--cached", "--binary") == staged_diff
    assert _git(repository, "diff", "--binary") == unstaged_diff
    assert _git(repository, "rev-parse", "HEAD").strip() == result.head
    assert _git(repository, "for-each-ref", "refs/stash") == ""
    assert (child / "child.txt").read_text() == "unsaved child contents"
    if mixed:
        _assert_snapshot_contents(repository, result)


@pytest.mark.asyncio
async def test_submodule_contents_only_are_not_captured(repository: Path) -> None:
    child, _ = _submodule_commits(repository)
    _ = (child / "child.txt").write_text("unsaved child contents")
    index = _index_bytes(repository)
    result = await create_git_checkpoint(repository)
    assert result.state == GitCheckpointState.ERROR
    assert result.snapshot_ref is None
    assert _index_bytes(repository) == index
    assert (child / "child.txt").read_text() == "unsaved child contents"
