# cspell:words MGTPEZY pathspecs textconv numstat
"""Measure staged production lines against fresh SwiftPM LLVM coverage."""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from pydantic import BaseModel, Field

from cortex.tools.execution.pre_commit_final_tree import StagedCandidate

SWIFT_CHANGED_LINE_THRESHOLD = 95
_HUNK = re.compile(rb"^@@ -[0-9]+(?:,[0-9]+)? \+([0-9]+)(?:,([0-9]+))? @@", re.M)
_LINE = re.compile(r"^[ \t]*([0-9]+)\|([^|]*)\|(.*)$")
_COUNT = re.compile(r"[0-9]+(?:\.[0-9]+)?[kMGTPEZY]?")


class SwiftLineCoverage(BaseModel):
    """Measured line counts and the exact locations that need tests."""

    executable: int = Field(ge=0, strict=True)
    covered: int = Field(ge=0, strict=True)
    uncovered: dict[str, tuple[int, ...]]

    def passed(self) -> bool:
        """Apply the fixed threshold, including a verified empty denominator."""
        return self.covered * 100 >= self.executable * SWIFT_CHANGED_LINE_THRESHOLD


def _diff(
    root: Path, candidate: StagedCandidate, *options: str, paths: tuple[str, ...] = ()
) -> bytes:
    if candidate.tree is None:
        raise ValueError("Missing staged tree for Swift changed-line coverage")
    return subprocess.check_output(
        [
            "git",
            "--no-optional-locks",
            "--literal-pathspecs",
            "-c",
            "core.fsmonitor=false",
            "diff",
            "--no-renames",
            "--no-ext-diff",
            "--no-textconv",
            "--no-color",
            "--no-relative",
            *options,
            candidate.head,
            candidate.tree,
            "--",
            *paths,
        ],
        cwd=root,
        stderr=subprocess.DEVNULL,
        timeout=10,
    )


def _additions(root: Path, candidate: StagedCandidate) -> dict[str, int]:
    additions: dict[str, int] = {}
    for record in _diff(root, candidate, "--numstat", "-z").split(b"\0")[:-1]:
        added, removed, path = record.split(b"\t", 2)
        if not added.isdigit() or not removed.isdigit():
            raise ValueError("A staged SwiftPM input is binary")
        additions[path.decode()] = int(added)
    return additions


def staged_production_lines(
    root: Path, candidate: StagedCandidate, production_files: tuple[str, ...]
) -> dict[str, frozenset[int]]:
    """Read new-line coordinates from the exact staged tree relative to HEAD."""
    additions = _additions(root, candidate)
    changed: dict[str, frozenset[int]] = {}
    for path in production_files:
        count = additions.get(path)
        if count is None:
            raise ValueError("Swift changed file missing from the staged diff")
        if count == 0:
            continue
        patch = _diff(
            root,
            candidate,
            "--unified=0",
            "--inter-hunk-context=0",
            paths=(path,),
        )
        changed[path] = _patch_lines(patch, count)
    return changed


def _patch_lines(patch: bytes, count: int) -> frozenset[int]:
    lines: set[int] = set()
    for start, size in _HUNK.findall(patch):
        first = int(start)
        lines.update(range(first, first + (int(size) if size else 1)))
    if len(lines) != count or 0 in lines:
        raise ValueError("Invalid new-line coordinates in staged Swift diff")
    return frozenset(lines)


def _line_map(source_path: Path, view: str) -> tuple[dict[int, bool], int]:
    """Read LLVM's line counts and verify that the view covers the entire source."""
    source = source_path.read_text(encoding="utf-8").splitlines()
    rendered = view.splitlines()
    if rendered and rendered[0] == f"{source_path}:":
        rendered = rendered[1:]
    while rendered and not rendered[-1]:
        _ = rendered.pop()
    if len(rendered) != len(source):
        raise ValueError("LLVM coverage is missing source line data")
    mapped: dict[int, bool] = {}
    for line, (expected, row) in enumerate(zip(source, rendered, strict=True), 1):
        match = _LINE.fullmatch(row)
        if match is None or int(match[1]) != line or match[3] != expected:
            raise ValueError("LLVM coverage does not match the changed source")
        count = match[2].strip()
        if count:
            if _COUNT.fullmatch(count) is None:
                raise ValueError("Invalid LLVM line execution count")
            mapped[line] = any(digit in count for digit in "123456789")
    return mapped, len(source)


def measure_swift_changed_lines(
    root: Path, changed: dict[str, frozenset[int]], views: dict[str, str] | None
) -> SwiftLineCoverage:
    """Measure staged production lines using LLVM's native per-line counts."""
    if not changed:
        return SwiftLineCoverage(executable=0, covered=0, uncovered={})
    if views is None or views.keys() != changed.keys():
        raise ValueError("Missing fresh coverage for changed SwiftPM source files")
    executable = covered = 0
    uncovered: dict[str, tuple[int, ...]] = {}
    for name, lines in changed.items():
        source_path = root.resolve() / name
        mapped, last_line = _line_map(source_path, views[name])
        if max(lines) > last_line:
            raise ValueError("Staged line coordinates are outside the source file")
        applicable = lines & mapped.keys()
        missing = tuple(sorted(line for line in applicable if not mapped[line]))
        executable += len(applicable)
        covered += len(applicable) - len(missing)
        if missing:
            uncovered[name] = missing
    return SwiftLineCoverage(
        executable=executable, covered=covered, uncovered=uncovered
    )
