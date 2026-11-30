"""Fix snapshots track durable working inputs without Git mutations."""

# cspell:ignore gitmodules

import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from cortex.tools.execution import pre_commit_fix_inputs as inputs


def _git_fixture(status: bytes, root: Path) -> MagicMock:
    def run(args: list[str], *, cwd: Path, **_: object) -> bytes:
        command = args[2]
        assert cwd == root
        if command == "status":
            assert ":(exclude).cortex/memory-bank/log.md" in args
            assert ":(exclude).cortex/temporal.db" in args
            return status
        assert command == "rev-parse"
        return b"a-head\n"

    return MagicMock(side_effect=run)


@pytest.mark.parametrize(
    ("status", "scope"),
    [
        (b"", inputs.FixScope.SOURCE),
        (b"?? draft.md\x00 M readme.MD\x00", inputs.FixScope.MARKDOWN),
        (b" M project.json\x00", inputs.FixScope.SOURCE),
        (b" M guide.md\x00 M source.py\x00", inputs.FixScope.MIXED),
    ],
)
def test_scope_needs_positive_markdown_evidence(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    status: bytes,
    scope: inputs.FixScope,
) -> None:
    monkeypatch.setattr(subprocess, "check_output", _git_fixture(status, tmp_path))

    result = inputs.capture_fix_inputs(tmp_path)

    assert result.change_scope is scope
    assert result.dirty_submodules == ()


def test_changed_bytes_untracked_links_and_modes_invalidate_inputs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    document = tmp_path / "changed.md"
    link = tmp_path / "draft.md"
    _ = document.write_text("before")
    link.symlink_to(document)
    monkeypatch.setattr(
        subprocess,
        "check_output",
        _git_fixture(b" M changed.md\x00?? draft.md\x00", tmp_path),
    )

    first = inputs.capture_fix_inputs(tmp_path)
    _ = document.write_text("after")
    edited = inputs.capture_fix_inputs(tmp_path)
    link.unlink()
    link.symlink_to("different.md")
    relinked = inputs.capture_fix_inputs(tmp_path)
    document.chmod(0o700)
    chmod = inputs.capture_fix_inputs(tmp_path)

    assert (
        len({version.fingerprint for version in (first, edited, relinked, chmod)}) == 4
    )


def test_head_changes_even_when_working_status_is_unchanged(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    unborn = subprocess.CalledProcessError(1, ["git", "rev-parse"])
    git = MagicMock(side_effect=[b"old\n", b"", b"new\n", b"", unborn, b""])
    monkeypatch.setattr(subprocess, "check_output", git)

    snapshots = [inputs.capture_fix_inputs(tmp_path) for _ in range(3)]

    assert len({state.fingerprint for state in snapshots}) == 3


def test_dirty_submodule_is_in_the_snapshot_without_a_commit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _ = (tmp_path / ".gitmodules").touch()
    child = tmp_path / "child"
    child.mkdir()
    _ = (child / ".git").touch()
    doc = child / "draft.md"
    _ = doc.write_text("first")

    def git(args: list[str], *, cwd: Path, **_: object) -> bytes:
        command = args[2]
        if command == "rev-parse":
            return b"head\n"
        if command == "ls-files":
            assert cwd == tmp_path
            return b"160000 head 0\tchild\x00"
        assert command == "status"
        return b"?? draft.md\x00" if cwd == child else b""

    monkeypatch.setattr(subprocess, "check_output", git)

    before = inputs.capture_fix_inputs(tmp_path)
    _ = doc.write_text("second")
    after = inputs.capture_fix_inputs(tmp_path)

    assert before.dirty_submodules == after.dirty_submodules == ("child",)
    assert after.change_scope is inputs.FixScope.MARKDOWN
    assert before.fingerprint != after.fingerprint
