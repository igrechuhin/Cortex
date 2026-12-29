"""Exact, bounded file images and local path identity for workflow snapshots."""

# cspell:ignore fchmod

import os
import stat
import unicodedata
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel, ConfigDict

from cortex.core.path_resolver import CortexResourceType, get_cortex_path

MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_PATHS = 64
MAX_TOTAL_BYTES = 16 * 1024 * 1024


def checked_path(root: Path, path: Path) -> Path:
    """Reject aliases before any symlink resolution or I/O through a parent."""
    target = root / path
    relative = target.relative_to(root)
    if not relative.parts or ".." in relative.parts or not str(relative).isprintable():
        raise ValueError(f"Invalid snapshot path: {path}")
    parent = root
    for part in relative.parts:
        parent /= part
        if part.casefold() == ".git" or parent.is_symlink():
            raise ValueError(f"Unsafe snapshot path: {path}")
    return target


def checked_targets(root: Path, session: Path, paths: list[Path]) -> list[Path]:
    """Canonical list order preserves a distinct entry for each original path."""
    if not 0 < len(paths) <= MAX_PATHS:
        raise ValueError(f"Expected 1 to {MAX_PATHS} snapshot paths")
    targets = [checked_path(root, path) for path in paths]
    keys = {unicodedata.normalize("NFC", str(p)).casefold() for p in targets}
    if len(keys) != len(targets):
        raise ValueError("Ambiguous duplicate snapshot path")
    protected = get_cortex_path(root, CortexResourceType.SESSION)
    for target in targets:
        if (
            target.is_relative_to(session)
            or target.is_relative_to(protected)
            or len(os.fsencode(target)) > 4096
        ):
            raise ValueError(f"Invalid snapshot target: {target}")
        if any(
            (parent / ".git").exists()
            for parent in target.parents
            if parent != root and parent.is_relative_to(root)
        ):
            raise ValueError(f"Nested repository: {target}")
    return targets


def directory_id(path: Path) -> tuple[int, int]:
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise ValueError(f"Not a directory: {path}")
    return info.st_dev, info.st_ino


def _stable_stat(info: os.stat_result) -> tuple[int, ...]:
    # AI: Reading the file can advance its own access time.
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_nlink,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _expected_links(info: os.stat_result, staged_link: Path | None) -> bool:
    if staged_link is None:
        return info.st_nlink == 1
    try:
        private = staged_link.lstat()
    except FileNotFoundError:
        return info.st_nlink == 1
    # AI: Only the two exact names left by an interrupted exclusive creation
    # may share a file. A symlink or third name cannot satisfy this check.
    return info.st_nlink == 2 and _stable_stat(private) == _stable_stat(info)


class FileSnapshot(BaseModel):
    """None is absence. Only regular files with verified links can be represented."""

    model_config = ConfigDict(
        extra="forbid", ser_json_bytes="base64", val_json_bytes="base64"
    )

    content: bytes | None
    mode: int
    identity: tuple[int, int, int] | None

    @classmethod
    def from_path(
        cls, path: Path, *, staged_link: Path | None = None
    ) -> "FileSnapshot":
        try:
            info = path.lstat()
        except FileNotFoundError:
            return cls(content=None, mode=0, identity=None)
        if not stat.S_ISREG(info.st_mode) or not _expected_links(info, staged_link):
            raise ValueError(f"Unsupported file or link: {path}")
        if info.st_size > MAX_FILE_BYTES or stat.S_IMODE(info.st_mode) > 0o777:
            raise ValueError(f"Unsupported size or permissions: {path}")
        with os.fdopen(
            os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb"
        ) as source:
            content = source.read(MAX_FILE_BYTES + 1)
            if len(content) != info.st_size or _stable_stat(
                os.fstat(source.fileno())
            ) != _stable_stat(info):
                raise ValueError(f"Unstable snapshot read: {path}")
        return cls(
            content=content,
            mode=stat.S_IMODE(info.st_mode),
            identity=(info.st_dev, info.st_ino, info.st_mtime_ns),
        )

    @classmethod
    def prepared(
        cls, staged: Path | None, content: bytes | None, mode: int
    ) -> "FileSnapshot":
        if staged is None:
            return cls(content=None, mode=0, identity=None)
        observed = cls.from_path(staged)
        if observed.content != content or observed.mode != mode:
            raise ValueError("Prepared file changed")
        return observed

    def require(self, path: Path) -> None:
        if self != FileSnapshot.from_path(path):
            raise ValueError(f"File ownership conflict: {path}")


def prepare_file(parent: Path, content: bytes, mode: int) -> Path:
    """Keep the staged inode on the same filesystem for exclusive creation."""
    with NamedTemporaryFile(dir=parent, delete=False) as output:
        path = Path(output.name)
        try:
            _ = output.write(content)
            output.flush()
            os.fchmod(output.fileno(), mode)
            os.fsync(output.fileno())
        except OSError:
            path.unlink(missing_ok=True)
            raise
    return path


def install_file(target: Path, staged: Path | None, expected: FileSnapshot) -> None:
    """Validate the expected file immediately before the directory operation."""
    expected.require(target)
    if staged is None:
        target.unlink()
    elif expected.content is None:
        # AI: A competing creator must win even after the final absence check.
        target.hardlink_to(staged)
        staged.unlink()
    else:
        _ = staged.replace(target)
