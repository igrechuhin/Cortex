"""Exercise public handoff with a real owned writer and scripted Git reads."""

import json
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from cortex.core import snapshot_git, snapshot_restore
from cortex.core.file_snapshot import FileStateCache, SnapshotManifest
from cortex.core.snapshot_image import FileSnapshot
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from cortex.tools.session.pipeline_handoff_io import get_file_state_cache
from tests.tools.pipeline_handoff_test_support import (
    patch_pipeline_handoff_project_root,
)


class GitObservations:
    def __init__(self, root: Path) -> None:
        self.metadata: Path | None = root / "metadata"
        self.index = root / "index"
        _ = self.index.write_bytes(b"user staged data")
        self.staged = b"original index entries"
        self.branch = b"refs/heads/main"
        self.head = b"1" * 40
        self.rewrite = False
        self.touched = b""
        self.unavailable = False

    def repository(self, root: Path) -> Path | None:
        assert root == self.index.parent
        return self.metadata

    def read(self, root: Path, *args: str) -> bytes:
        assert root == self.index.parent
        if self.unavailable:
            raise subprocess.CalledProcessError(1, args)
        if "symbolic-ref" in args:
            return self.branch
        if "rev-parse" in args:
            return self.head
        if "ls-files" in args:
            assert args[1:5] == ("-v", "--stage", "-z", "--")
            assert args[5:] == ("modified", "created", "skipped", "removed")
            return self.staged
        if "merge-base" in args:
            if self.rewrite:
                raise subprocess.CalledProcessError(1, args)
            return b""
        assert "rev-list" in args and "--full-history" in args
        assert args[-4:] == ("modified", "created", "skipped", "removed")
        return self.touched


@pytest.fixture
def git(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> GitObservations:
    patch_pipeline_handoff_project_root(monkeypatch, tmp_path)
    monkeypatch.setattr(
        "cortex.tools.session.workflow_preview.resolve_project_root_passively",
        AsyncMock(return_value=tmp_path),
    )
    observed = GitObservations(tmp_path)
    monkeypatch.setattr(snapshot_git, "git_metadata_directory", observed.repository)
    monkeypatch.setattr(snapshot_git, "runtime_git", observed.read)
    return observed


async def _mixed(root: Path) -> tuple[FileStateCache, str]:
    modified = root / "modified"
    _ = modified.write_bytes(b"\xff\r\n")
    modified.chmod(0o751)
    _ = (root / "skipped").write_bytes(b"unchanged")
    _ = (root / "removed").write_bytes(b"old")
    data = await pipeline_handoff(
        operation="snapshot",
        pipeline="implement",
        paths=["modified", "created", "skipped", "removed"],
    )
    result = json.loads(data)
    assert result["status"] == "ok", data
    key = str(result["snapshot_id"])
    cache = get_file_state_cache(str(result["session_id"]), root, "implement")
    cache.write_owned(key, modified, b"workflow", 0o600)
    cache.write_owned(key, Path("created"), b"created")
    cache.write_owned(key, Path("removed"), None)
    return cache, key


def _tree(root: Path) -> dict[Path, tuple[bytes, int, int]]:
    return {
        p: (p.read_bytes(), p.stat().st_mode, p.stat().st_mtime_ns)
        for p in root.rglob("*")
        if p.is_file()
    }


async def _request(key: str, operation: str = "rollback") -> str:
    return await pipeline_handoff(
        operation=operation, pipeline="implement", snapshot_id=key
    )


async def test_passive_rollback_preview(tmp_path: Path, git: GitObservations) -> None:
    _, key = await _mixed(tmp_path)
    _ = (tmp_path / "removed").write_bytes(b"user")
    before = _tree(tmp_path)

    first = await _request(key, "preview")
    second = await _request(key, "preview")

    assert first == second
    assert json.loads(first)["status"] == "conflict"
    assert list(json.loads(first)["actions"].values()) == [
        "replace",
        "remove",
        "skip",
        "create",
    ]
    assert "removed" in json.loads(first)["conflicts"][0]
    assert _tree(tmp_path) == before
    assert git.index.read_bytes() == b"user staged data"


@pytest.mark.parametrize(
    "conflict",
    ["late", "index", "branch", "rewrite", "reverted", "missing", "unavailable"],
)
async def test_conflict_prevents_all_writes(
    tmp_path: Path, git: GitObservations, conflict: str
) -> None:
    cache, key = await _mixed(tmp_path)
    if conflict == "late":
        _ = (tmp_path / "removed").write_bytes(b"user")
    if conflict == "index":
        git.staged = b"last path staged"
        _ = git.index.write_bytes(git.staged)
    if conflict == "branch":
        git.branch = b"refs/heads/other"
    if conflict in {"rewrite", "reverted"}:
        git.head = b"2" * 40
        git.rewrite = conflict == "rewrite"
        git.touched = b"affected earlier commit"
    if conflict == "missing":
        git.metadata = None
    git.unavailable = conflict == "unavailable"
    before = _tree(tmp_path)
    record = cache.record(key)

    result = json.loads(await _request(key))

    assert result["status"] == "conflict" and result["conflicts"]
    assert result["restored"] == []
    for path in [
        record,
        git.index,
        *(tmp_path / name for name in ("modified", "created", "skipped", "removed")),
    ]:
        assert path.exists() == (path in before)
        if path.exists():
            assert path.read_bytes() == before[path][0]


async def test_strict_preview_and_rollback_routing(
    tmp_path: Path, git: GitObservations
) -> None:
    _, key = await _mixed(tmp_path)
    before = _tree(tmp_path)

    result = await pipeline_handoff(
        "preview", "implement", snapshot_id=key, data={"operation": "rollback"}
    )
    assert json.loads(result)["status"] == "error"
    assert _tree(tmp_path) == before
    malformed = await pipeline_handoff(
        "rollback", "implement", data={"snapshot_id": key, "preview": True}
    )
    assert json.loads(malformed)["status"] == "error"
    assert (tmp_path / "modified").read_bytes() == b"workflow"
    assert git.index.read_bytes() == b"user staged data"


def _assert_original(root: Path) -> None:
    modified = root / "modified"
    assert modified.read_bytes() == b"\xff\r\n"
    assert modified.stat().st_mode & 0o777 == 0o751
    assert not (root / "created").exists()
    assert (root / "removed").read_bytes() == b"old"
    assert (root / "skipped").read_bytes() == b"unchanged"


async def test_restore_preserves_unrelated_commit_and_index(
    tmp_path: Path, git: GitObservations
) -> None:
    cache, key = await _mixed(tmp_path)
    git.head = b"2" * 40
    _ = git.index.write_bytes(b"user-only staged change")
    unrelated = tmp_path / "user"
    _ = unrelated.write_bytes(b"uncommitted")
    before = _tree(tmp_path)

    preview = json.loads(await _request(key, "preview"))
    assert preview["status"] == "ok" and _tree(tmp_path) == before
    result = json.loads(await _request(key))

    assert result["status"] == "ok"
    assert result["restored"] == [
        str(tmp_path / name) for name in ("modified", "created", "removed")
    ]
    _assert_original(tmp_path)
    after = _tree(tmp_path)
    for path in (git.index, unrelated, tmp_path / "skipped"):
        assert after[path] == before[path]
    with pytest.raises(ValueError, match="already started"):
        cache.write_owned(key, tmp_path / "skipped", b"late")


@pytest.mark.parametrize("cut", [1, 2, 3])
async def test_resume_after_each_replacement(
    tmp_path: Path, git: GitObservations, monkeypatch: pytest.MonkeyPatch, cut: int
) -> None:
    cache, key = await _mixed(tmp_path)
    original = snapshot_restore.install_file
    calls: list[Path] = []

    def interrupt(target: Path, staged: Path | None, expected: FileSnapshot) -> None:
        original(target, staged, expected)
        calls.append(target)
        if len(calls) == cut:
            raise OSError("injected interruption")

    monkeypatch.setattr(snapshot_restore, "install_file", interrupt)
    interrupted = json.loads(await _request(key))
    assert interrupted["status"] == "error" and len(calls) == cut
    assert "injected interruption" in interrupted["error"]
    assert json.loads(await _request(key))["status"] == "ok"
    record = cache.record(key)
    before = _tree(tmp_path)
    assert json.loads(await _request(key))["restored"] == []

    _assert_original(tmp_path)
    assert len(calls) == len(set(calls)) == 3
    assert _tree(tmp_path)[record] == before[record]
    assert git.index.read_bytes() == b"user staged data"


@pytest.mark.parametrize("cut", [1, 2, 3, 4, 5, 6])
async def test_retry_journal_failure(
    tmp_path: Path, git: GitObservations, monkeypatch: pytest.MonkeyPatch, cut: int
) -> None:
    _, key = await _mixed(tmp_path)
    original = SnapshotManifest.save
    writes = 0

    def interrupt(manifest: SnapshotManifest, record: Path) -> None:
        nonlocal writes
        writes += 1
        if writes == cut:
            raise OSError("journal unavailable")
        original(manifest, record)

    monkeypatch.setattr(SnapshotManifest, "save", interrupt)
    interrupted = json.loads(await _request(key))
    assert "journal unavailable" in interrupted["error"]
    result = json.loads(await _request(key))

    assert result["status"] == "ok"
    _assert_original(tmp_path)
    assert git.index.read_bytes() == b"user staged data"


@pytest.mark.parametrize("changed", ["modified", "created", "removed"])
async def test_resume_preserves_competing_edit(
    tmp_path: Path, git: GitObservations, monkeypatch: pytest.MonkeyPatch, changed: str
) -> None:
    _, key = await _mixed(tmp_path)
    original = snapshot_restore.install_file

    def interrupt(target: Path, staged: Path | None, expected: FileSnapshot) -> None:
        original(target, staged, expected)
        raise OSError("interrupted")

    with monkeypatch.context() as scope:
        scope.setattr(snapshot_restore, "install_file", interrupt)
        assert json.loads(await _request(key))["status"] == "error"
    _ = (tmp_path / changed).write_bytes(b"competing editor")
    before = _tree(tmp_path)
    result = json.loads(await _request(key))

    assert result["status"] == "conflict" and changed in result["conflicts"][0]
    assert git.index.read_bytes() == b"user staged data"
    for name in ("modified", "created", "removed"):
        path = tmp_path / name
        assert path.exists() == (path in before)
        if path.exists():
            assert path.read_bytes() == before[path][0]


async def test_last_instant_conflict_is_preserved(
    tmp_path: Path, git: GitObservations, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, key = await _mixed(tmp_path)
    original = snapshot_restore.install_file

    def race(target: Path, staged: Path | None, expected: FileSnapshot) -> None:
        _ = target.write_bytes(b"competing")
        original(target, staged, expected)

    monkeypatch.setattr(snapshot_restore, "install_file", race)
    result = json.loads(await _request(key))

    assert "modified" in result["error"]
    assert (tmp_path / "modified").read_bytes() == b"competing"
    assert git.index.read_bytes() == b"user staged data"


def _break_evidence(cache: FileStateCache, key: str, case: str) -> str:
    record = cache.record(key)
    if case == "legacy":
        key = "20261228T120000123456"
    if case == "missing":
        record.unlink()
    if case == "truncated":
        _ = record.write_bytes(record.read_bytes()[:90])
    if case == "foreign":
        foreign = cache.snapshot(
            [Path("modified"), Path("created"), Path("skipped"), Path("removed")]
        )
        _ = record.write_bytes(cache.record(foreign).read_bytes())
    return key


@pytest.mark.parametrize(
    "case",
    [
        "legacy",
        "missing",
        "truncated",
        "foreign",
        "symlink",
        "record_link",
        "pipeline",
        "unbound",
    ],
)
async def test_untrusted_rollback_preserves_targets(
    tmp_path: Path, git: GitObservations, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    cache, key = await _mixed(tmp_path)
    key = _break_evidence(cache, key, case)
    if case == "symlink":
        (tmp_path / "removed").symlink_to(git.index)
    if case == "record_link":
        record = cache.record(key)
        record.unlink()
        record.symlink_to(git.index)
    if case == "unbound":
        monkeypatch.setenv("CORTEX_PIPELINE_SESSION_ID", "other")
    pipeline = "commit" if case == "pipeline" else "implement"
    before = _tree(tmp_path)

    raw = await pipeline_handoff(
        operation="rollback", pipeline=pipeline, snapshot_id=key
    )

    assert json.loads(raw)["status"] == "error"
    for path in (
        tmp_path / "modified",
        tmp_path / "created",
        tmp_path / "skipped",
        git.index,
    ):
        assert _tree(tmp_path)[path] == before[path]
    assert (tmp_path / "removed").is_symlink() == (case == "symlink")


async def test_ambiguous_identity_and_routes_are_refused(
    tmp_path: Path, git: GitObservations
) -> None:
    _, key = await _mixed(tmp_path)
    request = {"snapshot_id": key}
    for raw in [
        await pipeline_handoff("rollback", "implement", snapshot_id=key, data=request),
        await pipeline_handoff(
            "rollback", "implement", data={**request, "operation": "clear"}
        ),
        await pipeline_handoff("snapshot", "implement", paths=["modified", "modified"]),
        await pipeline_handoff(
            "snapshot", "implement", data={"paths": ["modified", 4]}
        ),
    ]:
        assert json.loads(raw)["status"] == "error"
    assert (tmp_path / "modified").read_bytes() == b"workflow"
    assert git.index.read_bytes() == b"user staged data"
