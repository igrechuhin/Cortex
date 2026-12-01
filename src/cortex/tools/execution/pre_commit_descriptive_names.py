"""Check high-confidence plan markers in new names within the quality candidate."""

from __future__ import annotations

import os
import re
import subprocess
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints, TypeAdapter

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.services.framework_adapters.base import CheckResult
from cortex.tools.execution.pre_commit_name_declarations import (
    python_declarations,
    swift_declarations,
)

DESCRIPTIVE_NAMES_CHECK = "descriptive_names"
_EXCEPTIONS_FILE = "descriptive-names.json"
_MARKER = re.compile(
    r"^_*(?:(?i:tw)0[0-9]+|(?i:plan|task|experiment|sprint|phase)[_-]?[0-9]+)"
    + r"(?=$|[_\-.]|[A-Z])"
)
_DECLARATIONS = {".py": python_declarations, ".swift": swift_declarations}

_RequiredText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _ExceptionEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: _RequiredText
    name: _RequiredText
    source: _RequiredText


_EXCEPTIONS = TypeAdapter(list[_ExceptionEntry])


class _ChangedPath(BaseModel):
    path: str
    present_in_head: bool
    present_in_candidate: bool
    baseline_blob: str = ""
    staged_blob: str = ""


class _CandidateName(BaseModel):
    path: str
    name: str
    line: int | None = None

    def key(self) -> tuple[bool, str]:
        """Keep declaration names and filenames in separate comparisons."""
        return self.line is None, self.name

    def diagnostic(self) -> str:
        """Use normal file and line formatting for actionable gate feedback."""
        location = self.path if self.line is None else f"{self.path}:{self.line}"
        return f"{location}: {self.name!r} contains a tracking code. Choose a name that describes its domain role."


def _git(root: Path, *args: str, quiet: tuple[int, ...] = ()) -> bytes:
    try:
        return subprocess.check_output(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
            cwd=root,
            stderr=subprocess.PIPE,
            timeout=30,
        )
    except subprocess.CalledProcessError as exc:
        if exc.returncode in quiet:
            return b""
        raise


def _active_changes(root: Path, staged: bool) -> dict[str, _ChangedPath]:
    head = _git(root, "rev-parse", "--verify", "--quiet", "HEAD", quiet=(1,)).strip()
    if not head and not staged:
        paths = _git(root, "ls-files", "--cached", "-z")
        return {
            path: _ChangedPath(
                path=path, present_in_head=False, present_in_candidate=True
            )
            for path in _git_paths(paths)
        }
    args = ["--cached"] if staged else []
    if head:
        args.append(head.decode("ascii"))
    changes = _git(
        root,
        "diff",
        "--raw",
        "-z",
        "--no-abbrev",
        "--relative",
        "--no-renames",
        "--no-ext-diff",
        "--ignore-submodules=dirty",
        *args,
        "--",
    )
    return {change.path: change for change in _parse_changes(changes)}


def _parse_changes(changes: bytes) -> Iterator[_ChangedPath]:
    if not changes:
        return
    fields = changes.removesuffix(b"\0").split(b"\0")
    for header, path in zip(fields[::2], fields[1::2], strict=True):
        before_mode, after_mode, before, after, status = header.removeprefix(
            b":"
        ).split()
        if status == b"U":
            raise ValueError(
                f"Resolve the unmerged candidate path {os.fsdecode(path)!r}."
            )
        yield _ChangedPath(
            path=os.fsdecode(path),
            present_in_head=before_mode != b"000000",
            present_in_candidate=after_mode != b"000000",
            baseline_blob=(
                before.decode("ascii") if before_mode.startswith(b"100") else ""
            ),
            staged_blob=after.decode("ascii") if after_mode.startswith(b"100") else "",
        )


def _git_paths(paths: bytes) -> Iterator[str]:
    for raw in paths.split(b"\0"):
        if raw and not raw.endswith(b"/"):
            yield os.fsdecode(raw)


def _current_changes(root: Path, staged: bool) -> list[_ChangedPath]:
    changes = _active_changes(root, staged)
    if not staged:
        untracked = _git(root, "ls-files", "--others", "--exclude-standard", "-z")
        for path in _git_paths(untracked):
            if existing := changes.get(path):
                existing.present_in_candidate = True
            else:
                changes[path] = _ChangedPath(
                    path=path, present_in_head=False, present_in_candidate=True
                )
    return sorted(changes.values(), key=lambda change: change.path)


def _read_working(root: Path, path: str) -> bytes | None:
    candidate = root / path
    # AI: A tracked path can be replaced by a symlink, including a symlinked parent.
    if candidate.resolve() == candidate and candidate.is_file():
        return candidate.read_bytes()
    return None


def _exception_entries(root: Path, staged: bool) -> set[tuple[str, str]]:
    config = get_cortex_path(root, CortexResourceType.CONFIG) / _EXCEPTIONS_FILE
    path = config.relative_to(root).as_posix()
    if staged:
        index = _git(root, "ls-files", "--stage", "-z", "--", path)
        if not index:
            return set()
        metadata, _, _ = index.partition(b"\t")
        mode, blob, stage = metadata.split()
        if stage != b"0" or not mode.startswith(b"100"):
            raise ValueError(f"{path} must be a regular file in the candidate.")
        data = _git(root, "cat-file", "blob", blob.decode("ascii"))
    else:
        data = _read_working(root, path)
        if data is None:
            return set()
    try:
        return {(entry.path, entry.name) for entry in _EXCEPTIONS.validate_json(data)}
    except ValueError as exc:
        raise ValueError(
            f"{path} must contain an array of path, name, and source entries."
        ) from exc


def _candidate_names(
    root: Path, change: _ChangedPath, *, baseline: bool, staged: bool
) -> Iterator[_CandidateName]:
    if not (change.present_in_head if baseline else change.present_in_candidate):
        return
    filename = Path(change.path).name
    if _MARKER.match(filename):
        yield _CandidateName(path=change.path, name=filename)
    declarations = _DECLARATIONS.get(Path(filename).suffix)
    if declarations is None:
        return
    if baseline or staged:
        blob = change.baseline_blob if baseline else change.staged_blob
        source = _git(root, "cat-file", "blob", blob) if blob else None
    else:
        source = _read_working(root, change.path)
    if source is not None:
        for name, line in declarations(source):
            if _MARKER.match(name):
                yield _CandidateName(path=change.path, name=name, line=line)


def _introduced_names(root: Path, staged: bool) -> Iterator[_CandidateName]:
    candidates = _current_changes(root, staged)
    previous: Counter[tuple[str, tuple[bool, str]]] = Counter()
    unmatched: list[_CandidateName] = []
    for change in candidates:
        previous.update(
            (name.path, name.key())
            for name in _candidate_names(root, change, baseline=True, staged=staged)
        )
        for name in _candidate_names(root, change, baseline=False, staged=staged):
            key = name.path, name.key()
            if previous[key]:
                previous[key] -= 1
            else:
                unmatched.append(name)
    # AI: Spend the same-path baseline first, then credit names carried across moves.
    moved: Counter[tuple[bool, str]] = Counter()
    for (_, name_key), count in previous.items():
        moved[name_key] += count
    for name in unmatched:
        if moved[name.key()]:
            moved[name.key()] -= 1
        else:
            yield name


def check_descriptive_names(root: Path, *, staged: bool) -> CheckResult:
    """Compare candidate names with Git's baseline without changing the index."""
    root = root.resolve()
    try:
        if (
            _git(root, "rev-parse", "--is-inside-work-tree", quiet=(128,)).strip()
            != b"true"
        ):
            return CheckResult(
                check_type=DESCRIPTIVE_NAMES_CHECK,
                success=True,
                output="No Git baseline",
            )
        exceptions = _exception_entries(root, staged)
        errors = [
            name.diagnostic()
            for name in _introduced_names(root, staged)
            if (name.path, name.name) not in exceptions
        ]
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        errors = [f"Could not check descriptive names: {exc}"]
    return CheckResult(
        check_type=DESCRIPTIVE_NAMES_CHECK,
        success=not errors,
        output="\n".join(errors) if errors else "Descriptive names check passed",
        errors=errors,
    )
