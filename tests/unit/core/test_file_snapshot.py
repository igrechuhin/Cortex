"""Workflow ownership, exact byte images and session isolation."""

import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from cortex.core.file_snapshot import FileStateCache
from cortex.core.snapshot_image import MAX_FILE_BYTES, FileSnapshot
from cortex.core.snapshot_restore import inspect_rollback, restore_snapshot


@pytest.fixture
def cache(tmp_path: Path) -> FileStateCache:
    return FileStateCache(tmp_path / "session", tmp_path, "implement")


def test_exact_bytes_absence_and_colliding_names(
    tmp_path: Path, cache: FileStateCache
) -> None:
    first, second = tmp_path / "a__b", tmp_path / "a/b"
    second.parent.mkdir()
    _ = first.write_bytes(b"\xff\r\n")
    first.chmod(0o751)

    key = cache.snapshot([first, second])
    left, right = cache.load(key).files

    assert left.before.content == first.read_bytes()
    assert left.before.mode == 0o751
    assert right.before.content is None
    assert right.before.identity is None
    assert left.path != right.path


def test_owned_write_records_only_observed_changes(
    tmp_path: Path, cache: FileStateCache
) -> None:
    old = tmp_path / "old"
    new = tmp_path / "new"
    same = tmp_path / "same"
    _ = old.write_bytes(b"before")
    _ = same.write_bytes(b"unchanged")
    key = cache.snapshot([old, new, same])

    cache.write_owned(key, old, None)
    cache.write_owned(key, new, b"\x00\xfe", 0o755)
    cache.write_owned(key, same, b"unchanged")

    removed, created, skipped = cache.load(key).files
    assert removed.after == FileSnapshot.from_path(old)
    assert not old.exists()
    assert created.after == FileSnapshot.from_path(new)
    assert new.read_bytes() == b"\x00\xfe"
    assert skipped.after is None


def test_write_refuses_later_editor_change(
    tmp_path: Path, cache: FileStateCache
) -> None:
    target = tmp_path / "source"
    key = cache.snapshot([target])
    _ = target.write_bytes(b"user")

    with pytest.raises(ValueError, match="ownership conflict"):
        cache.write_owned(key, target, b"agent")

    assert target.read_bytes() == b"user"
    assert cache.load(key).files[0].after is None


def test_write_refuses_unknown_or_duplicate_target(
    tmp_path: Path, cache: FileStateCache
) -> None:
    target = tmp_path / "source"
    key = cache.snapshot([target])
    cache.write_owned(key, target, b"workflow")

    for name in (target, tmp_path / "outside"):
        with pytest.raises(ValueError, match="pending operation"):
            cache.write_owned(key, name, b"unexpected")

    assert target.read_bytes() == b"workflow"


@pytest.mark.parametrize(
    "paths",
    [
        [],
        ["a", "a"],
        ["a", "A"],
        ["../outside"],
        [".git/HEAD"],
        ["session/a"],
        ["."],
        ["a\nb"],
    ],
)
def test_reject_invalid_paths(paths: list[str], cache: FileStateCache) -> None:
    with pytest.raises(ValueError):
        _ = cache.snapshot([Path(p) for p in paths])
    assert cache.list_snapshots() == []


def test_unsupported_files(tmp_path: Path, cache: FileStateCache) -> None:
    original = tmp_path / "src"
    _ = original.write_bytes(b"before")
    folder = tmp_path / "folder"
    folder.mkdir()
    link = tmp_path / "symlink"
    link.symlink_to(folder)
    alias = tmp_path / "hardlink"
    alias.hardlink_to(original)

    for target in (folder, link, link / "child", alias, original):
        with pytest.raises(ValueError):
            _ = cache.snapshot([target])

    assert original.read_bytes() == b"before"


def test_oversized_file_refused(tmp_path: Path, cache: FileStateCache) -> None:
    target = tmp_path / "source"
    key = cache.snapshot([target])
    with pytest.raises(ValueError, match="Unsupported"):
        cache.write_owned(key, target, b"x" * (MAX_FILE_BYTES + 1))
    assert not target.exists()
    _ = target.write_bytes(b"x" * (MAX_FILE_BYTES + 1))
    with pytest.raises(ValueError, match="Unsupported"):
        _ = cache.snapshot([target])


def test_foreign_or_truncated_evidence(tmp_path: Path, cache: FileStateCache) -> None:
    key = cache.snapshot([Path("source")])
    other = FileStateCache(cache.session, tmp_path, "commit")
    with pytest.raises(ValueError, match="Foreign"):
        _ = other.load(key)
    _ = cache.record(key).write_bytes(b"truncated")
    with pytest.raises(ValueError, match="Incomplete"):
        _ = cache.load(key)


def test_snapshot_lifecycle(cache: FileStateCache) -> None:
    assert cache.list_snapshots() == []
    first = cache.snapshot([Path("source")])
    second = cache.snapshot([Path("source")])
    assert cache.list_snapshots() == [first, second]

    cache.drop(first)
    assert cache.list_snapshots() == [second]
    cache.drop_all()
    assert cache.list_snapshots() == []


def test_parent_replacement_not_owned(tmp_path: Path, cache: FileStateCache) -> None:
    folder = tmp_path / "old"
    folder.mkdir()
    target = folder / "new"
    key = cache.snapshot([target])

    _ = folder.rename(tmp_path / "moved")
    folder.mkdir()

    with pytest.raises(ValueError, match="Parent changed"):
        cache.write_owned(key, target, b"new")
    assert not target.exists()


def test_nested_repository_and_non_directory(
    tmp_path: Path, cache: FileStateCache
) -> None:
    nested = tmp_path / "nested"
    (nested / ".git").mkdir(parents=True)
    file = tmp_path / "plain"
    _ = file.write_bytes(b"original")
    with pytest.raises(ValueError, match="Nested repository"):
        _ = cache.snapshot([nested / "target"])
    with pytest.raises((OSError, ValueError)):
        _ = cache.snapshot([file / "child"])


def test_prepared_bytes_must_match(tmp_path: Path) -> None:
    target = tmp_path / "changed"
    _ = target.write_bytes(b"other")
    with pytest.raises(ValueError, match="Prepared file changed"):
        _ = FileSnapshot.prepared(target, b"original", 0o600)


def test_refuse_extra_manifest_link(cache: FileStateCache, tmp_path: Path) -> None:
    operation = cache.snapshot([Path("value")])
    (tmp_path / "alias").hardlink_to(cache.record(operation))
    with pytest.raises(ValueError, match="Invalid snapshot evidence"):
        _ = cache.load(operation)


def test_refuse_unknown_manifest_shape(cache: FileStateCache) -> None:
    import hashlib

    operation = cache.snapshot([Path("value")])
    missing = b"{}"
    _ = cache.record(operation).write_bytes(
        hashlib.sha256(missing).hexdigest().encode() + b"\n" + missing
    )
    with pytest.raises(ValueError, match="Unsupported snapshot evidence"):
        _ = cache.load(operation)


@pytest.mark.parametrize(
    "changed",
    [
        "st_atime",
        "st_ctime_ns",
        "st_mtime_ns",
        "st_nlink",
        "st_ino",
        "st_mode",
        "st_size",
    ],
)
def test_read_stability_ignores_only_access_time(tmp_path: Path, changed: str) -> None:
    target = tmp_path / "source"
    _ = target.write_bytes(b"input")
    info = target.lstat()
    observed = SimpleNamespace(
        st_dev=info.st_dev,
        st_ino=info.st_ino,
        st_mode=info.st_mode,
        st_nlink=info.st_nlink,
        st_size=info.st_size,
        st_atime=info.st_atime,
        st_mtime_ns=info.st_mtime_ns,
        st_ctime_ns=info.st_ctime_ns,
    )
    setattr(observed, changed, getattr(info, changed) + 1)

    with patch.object(os, "fstat", return_value=observed):
        if changed == "st_atime":
            assert FileSnapshot.from_path(target).content == b"input"
        else:
            with pytest.raises(ValueError, match="Unstable"):
                _ = FileSnapshot.from_path(target)


def _interrupted_create(
    cache: FileStateCache, target: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[str, Path]:
    _ = target.write_bytes(b"original")
    key = cache.snapshot([target])
    cache.write_owned(key, target, None)
    original = Path.unlink

    def interrupt(path: Path, missing_ok: bool = False) -> None:
        if path.exists() and target.exists() and path.samefile(target):
            raise OSError("interrupted after exclusive creation")
        original(path, missing_ok=missing_ok)

    with monkeypatch.context() as scope:
        scope.setattr(Path, "unlink", interrupt)
        with pytest.raises(OSError, match="exclusive creation"):
            _ = restore_snapshot(cache, key)
    staged = cache.load(key).files[0].staged_link
    assert staged is not None and staged.samefile(target)
    assert target.stat().st_nlink == 2
    return key, staged


def test_resume_exclusive_creation(
    cache: FileStateCache, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "source"
    key, staged = _interrupted_create(cache, target, monkeypatch)
    inode = target.stat().st_ino

    preview = inspect_rollback(cache.load(key), preview=True)
    assert preview.status == "ok" and staged.exists()
    assert restore_snapshot(cache, key).status == "ok"

    assert not staged.exists() and target.stat().st_nlink == 1
    assert target.stat().st_ino == inode
    assert target.read_bytes() == b"original"
    assert restore_snapshot(cache, key).restored == []


@pytest.mark.parametrize("case", ["relocated", "extra", "edited", "external"])
def test_never_adopt_foreign_links(
    cache: FileStateCache, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, case: str
) -> None:
    target = tmp_path / "source"
    key, staged = _interrupted_create(cache, target, monkeypatch)
    other = tmp_path / "other"
    if case == "relocated":
        _ = staged.rename(other)
    if case == "extra":
        other.hardlink_to(target)
    if case == "edited":
        _ = target.write_bytes(b"user")
    if case == "external":
        manifest = cache.load(key)
        manifest.files[0].staged_link = other
        manifest.save(cache.record(key))
        with pytest.raises(ValueError, match="private staging"):
            _ = restore_snapshot(cache, key)
    else:
        assert restore_snapshot(cache, key).status == "conflict"
    assert target.read_bytes() == (b"user" if case == "edited" else b"original")
    assert target.stat().st_nlink == (3 if case == "extra" else 2)
