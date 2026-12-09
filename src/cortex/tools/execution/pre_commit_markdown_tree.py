"""Check owned Markdown links against a Commit candidate's Git objects."""

from __future__ import annotations

import os
import subprocess
from collections import deque
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from enum import Enum
from io import BytesIO
from pathlib import Path, PurePosixPath
from urllib.parse import unquote_to_bytes, urlsplit

from markdown_it import MarkdownIt

from cortex.core.quality_scope import (
    SKILL_INSTALL_ROOT,
    SKILL_LOCK_NAME,
    locked_skill_names,
)
from cortex.tools.files.markdown_link_validation import BrokenLink
from cortex.tools.files.markdown_lint_core import is_markdown_source_path


class _TreeMode(bytes, Enum):
    DIRECTORY = b"040000"
    FILE = b"100644"
    EXECUTABLE = b"100755"
    SYMLINK = b"120000"
    SUBMODULE = b"160000"


_REGULAR_FILES = {_TreeMode.FILE, _TreeMode.EXECUTABLE}


@dataclass(frozen=True, slots=True)
class _Entry:
    mode: _TreeMode
    oid: bytes


def _git(root: Path, *args: str, stdin: bytes | None = None) -> bytes:
    return subprocess.check_output(
        ["git", "--no-replace-objects", *args],
        cwd=root,
        input=stdin,
        stderr=subprocess.PIPE,
        timeout=30,
    )


def _tree_entries(root: Path, tree: str) -> dict[PurePosixPath, _Entry]:
    entries: dict[PurePosixPath, _Entry] = {}
    for record in _git(root, "ls-tree", "-rtz", tree, "--").split(b"\0"):
        if record:
            header, path = record.split(b"\t", 1)
            mode, _, oid = header.split()
            entries[PurePosixPath(os.fsdecode(path))] = _Entry(_TreeMode(mode), oid)
    return entries


def _blobs(root: Path, object_ids: Iterable[bytes]) -> dict[bytes, bytes]:
    ids = tuple(dict.fromkeys(object_ids))
    if not ids:
        return {}
    # AI: Only Markdown, the ownership lock and symlinks need blob contents.
    batch = BytesIO(_git(root, "cat-file", "--batch", stdin=b"\n".join(ids) + b"\n"))
    blobs: dict[bytes, bytes] = {}
    for oid in ids:
        header = batch.readline().split()
        if len(header) != 3 or header[:2] != [oid, b"blob"]:
            raise ValueError(f"Could not read staged Git blob {oid.decode()}")
        size = int(header[2])
        blob = batch.read(size)
        if len(blob) != size or batch.read(1) != b"\n":
            raise ValueError(f"Incomplete staged Git blob {oid.decode()}")
        blobs[oid] = blob
    return blobs


class _GitTree:
    def __init__(self, root: Path, tree: str) -> None:
        self.root = root
        self.entries = _tree_entries(root, tree)
        self.links = self._symlinks(root, self.entries)
        self.submodules_read: set[PurePosixPath] = set()

    @staticmethod
    def _symlinks(
        root: Path, entries: dict[PurePosixPath, _Entry]
    ) -> dict[PurePosixPath, str]:
        links = {
            path: entry.oid
            for path, entry in entries.items()
            if entry.mode is _TreeMode.SYMLINK
        }
        contents = _blobs(root, links.values())
        return {path: os.fsdecode(contents[oid]) for path, oid in links.items()}

    def _read_submodule(self, path: PurePosixPath, entry: _Entry) -> None:
        if path in self.submodules_read:
            return
        self.submodules_read.add(path)
        repo = self.root / path
        if repo.resolve() != repo or not (repo / ".git").exists():
            return
        # AI: Use the initialized repository only to locate the pinned commit's
        # objects. Its current checkout cannot prove that a target was committed.
        try:
            entries = _tree_entries(repo, entry.oid.decode())
            links = self._symlinks(repo, entries)
        except subprocess.CalledProcessError:
            return
        self.entries.update({path / child: value for child, value in entries.items()})
        self.links.update({path / child: target for child, target in links.items()})

    def _symlink_parts(self, path: PurePosixPath, depth: int) -> list[str]:
        target = self.links[path]
        if depth > 40 or not target or target.startswith("/"):
            return []
        return target.split("/")

    def contains_target(self, source: PurePosixPath, target: str) -> bool:
        if target.startswith("/"):
            return False
        position = source.parent
        pending = deque(target.split("/"))
        symlinks_followed = 0
        while pending:
            component = pending.popleft()
            if component in {"", "."}:
                continue
            if component == "..":
                if not position.parts:
                    return False
                position = position.parent
                continue
            position /= component
            entry = self.entries.get(position)
            if entry is None:
                return False
            if entry.mode is _TreeMode.SYMLINK:
                symlinks_followed += 1
                if not (parts := self._symlink_parts(position, symlinks_followed)):
                    return False
                pending.extendleft(reversed(parts))
                position = position.parent
            elif pending and entry.mode is _TreeMode.SUBMODULE:
                self._read_submodule(position, entry)
            elif pending and entry.mode is not _TreeMode.DIRECTORY:
                return False
        return True

    def owned_markdown(self) -> Iterator[tuple[PurePosixPath, str]]:
        lock = self.entries.get(PurePosixPath(SKILL_LOCK_NAME))
        vendor_roots: set[PurePosixPath] = set()
        if lock is not None and lock.mode in _REGULAR_FILES:
            for name in locked_skill_names(_blobs(self.root, [lock.oid])[lock.oid]):
                root = PurePosixPath(SKILL_INSTALL_ROOT) / name
                marker = self.entries.get(root / "SKILL.md")
                if marker is not None and marker.mode in _REGULAR_FILES:
                    vendor_roots.add(root)
        sources = {
            path: entry.oid
            for path, entry in self.entries.items()
            if entry.mode in _REGULAR_FILES
            and is_markdown_source_path(path)
            and vendor_roots.isdisjoint(path.parents)
        }
        blobs = _blobs(self.root, sources.values())
        for path, oid in sources.items():
            yield path, blobs[oid].decode("utf-8-sig")


def _destinations(parser: MarkdownIt, contents: str) -> Iterator[tuple[int, str]]:
    for block in parser.parse(contents):
        if block.map is None:
            continue
        for inline in block.children or ():
            if inline.type == "link_open":
                target = inline.attrGet("href")
            elif inline.type == "image":
                target = inline.attrGet("src")
            else:
                continue
            if isinstance(target, str):
                yield block.map[0] + 1, target


def _relative_path(destination: str) -> str:
    if destination.startswith("/"):
        return ""
    url = urlsplit(destination)
    return "" if url.scheme else os.fsdecode(unquote_to_bytes(url.path))


def find_broken_staged_links(root: Path, tree: str) -> list[BrokenLink]:
    """Validate relative file paths in every owned Markdown blob in the tree."""
    git_tree = _GitTree(root.resolve(), tree)
    parser = MarkdownIt("commonmark")
    broken: list[BrokenLink] = []
    for source, contents in git_tree.owned_markdown():
        if "[" not in contents:
            continue
        for line, destination in _destinations(parser, contents):
            path = _relative_path(destination)
            if path and not git_tree.contains_target(source, path):
                broken.append(BrokenLink(source.as_posix(), line, destination))
    return broken
