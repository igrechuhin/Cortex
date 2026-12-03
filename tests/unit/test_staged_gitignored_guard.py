"""Tests for check_staged_gitignored — the gitignored-files-in-staging guard.

Covers the fix that prevents accidentally committing gitignored files by
detecting them in the staging area before Phase A runs.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from cortex.tools.execution.pre_commit_submodule_guard import check_staged_gitignored


def _make_completed(
    stdout: str, returncode: int = 0
) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(["git"], returncode, stdout, "")


class TestCheckStagedGitignored:
    def test_returns_empty_when_no_git_dir(self, tmp_path: Path) -> None:
        result = check_staged_gitignored(tmp_path)
        assert result == []

    def test_returns_empty_when_nothing_staged(self, tmp_path: Path) -> None:
        (tmp_path / ".git").mkdir()
        diff_proc = _make_completed("")
        with patch(
            "cortex.tools.execution.pre_commit_submodule_guard.subprocess.run",
            return_value=diff_proc,
        ):
            result = check_staged_gitignored(tmp_path)
        assert result == []

    def test_returns_empty_when_no_ignored_files_staged(self, tmp_path: Path) -> None:
        (tmp_path / ".git").mkdir()
        diff_proc = _make_completed("A\0src/foo.py\0A\0src/bar.py\0")
        # check-ignore returns exit 1 (no matches) with empty stdout
        ignore_proc = _make_completed("", returncode=1)
        with patch(
            "cortex.tools.execution.pre_commit_submodule_guard.subprocess.run",
            side_effect=[diff_proc, ignore_proc],
        ):
            result = check_staged_gitignored(tmp_path)
        assert result == []

    def test_returns_ignored_files_when_present(self, tmp_path: Path) -> None:
        (tmp_path / ".git").mkdir()
        diff_proc = _make_completed(
            "A\0src/foo.py\0A\0.cortex/history/activeContext_v11.md\0"
        )
        ignore_proc = _make_completed(".cortex/history/activeContext_v11.md\0")
        with patch(
            "cortex.tools.execution.pre_commit_submodule_guard.subprocess.run",
            side_effect=[diff_proc, ignore_proc],
        ):
            result = check_staged_gitignored(tmp_path)
        assert result == [".cortex/history/activeContext_v11.md"]

    def test_returns_multiple_ignored_files(self, tmp_path: Path) -> None:
        (tmp_path / ".git").mkdir()
        diff_proc = _make_completed(
            "A\0src/foo.py\0"
            + "A\0.cortex/history/activeContext_v11.md\0"
            + "A\0.cortex/history/progress_v11.md\0"
        )
        ignore_proc = _make_completed(
            ".cortex/history/activeContext_v11.md\0.cortex/history/progress_v11.md\0"
        )
        with patch(
            "cortex.tools.execution.pre_commit_submodule_guard.subprocess.run",
            side_effect=[diff_proc, ignore_proc],
        ):
            result = check_staged_gitignored(tmp_path)
        assert result == [
            ".cortex/history/activeContext_v11.md",
            ".cortex/history/progress_v11.md",
        ]

    def test_returns_empty_on_diff_timeout(self, tmp_path: Path) -> None:
        (tmp_path / ".git").mkdir()
        with patch(
            "cortex.tools.execution.pre_commit_submodule_guard.subprocess.run",
            side_effect=subprocess.TimeoutExpired(["git"], 60),
        ):
            result = check_staged_gitignored(tmp_path)
        assert result == []

    def test_returns_empty_on_check_ignore_error_exit(self, tmp_path: Path) -> None:
        (tmp_path / ".git").mkdir()
        diff_proc = _make_completed("A\0.cortex/history/activeContext_v11.md\0")
        ignore_proc = _make_completed("", returncode=128)
        with patch(
            "cortex.tools.execution.pre_commit_submodule_guard.subprocess.run",
            side_effect=[diff_proc, ignore_proc],
        ):
            result = check_staged_gitignored(tmp_path)
        assert result == []

    def test_returns_empty_on_diff_nonzero_exit(self, tmp_path: Path) -> None:
        (tmp_path / ".git").mkdir()
        diff_proc = _make_completed("", returncode=128)
        with patch(
            "cortex.tools.execution.pre_commit_submodule_guard.subprocess.run",
            return_value=diff_proc,
        ):
            result = check_staged_gitignored(tmp_path)
        assert result == []


def _run_git(repo: Path, *args: str) -> None:
    _ = subprocess.run(
        ["git", *args], cwd=repo, check=True, capture_output=True, timeout=10
    )


@pytest.fixture
def ignored_tracked_repo(tmp_path: Path) -> Path:
    _run_git(tmp_path, "init")
    _run_git(tmp_path, "config", "user.name", "Test User")
    _run_git(tmp_path, "config", "user.email", "test@example.org")
    database = tmp_path / ".cortex/experience/experience.db"
    database.parent.mkdir(parents=True)
    _ = database.write_text("old database")
    _ = (tmp_path / "tracked.log").write_text("old artifact")
    _ = (tmp_path / ".gitignore").write_text("*.log\n*.db\n!/.cortex/temporal.db\n")
    _run_git(tmp_path, "add", "-f", "--", "tracked.log", ".cortex", ".gitignore")
    _run_git(tmp_path, "commit", "-m", "Track legacy artifacts")
    return tmp_path


def test_reports_force_staged_additions_and_modified_live_database(
    ignored_tracked_repo: Path,
) -> None:
    repo = ignored_tracked_repo
    database = ".cortex/experience/experience.db"
    new_log = "new log\nrecord.log"
    expected_paths = {new_log, database}
    for name in (*expected_paths, "tracked.log", ".cortex/temporal.db"):
        _ = (repo / name).write_text("new content")
    _run_git(repo, "add", "-f", "--", *sorted(expected_paths))
    _run_git(repo, "add", "--", "tracked.log", ".cortex/temporal.db")
    assert set(check_staged_gitignored(repo)) == expected_paths


def test_allows_removal_of_ignored_database_without_removing_worktree_file(
    ignored_tracked_repo: Path,
) -> None:
    repo = ignored_tracked_repo
    database = ".cortex/experience/experience.db"
    _run_git(repo, "rm", "--cached", "--", database)
    assert (repo / database).is_file()
    assert check_staged_gitignored(repo) == []
