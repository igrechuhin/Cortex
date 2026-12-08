"""Fresh line coverage from all SwiftPM native bundles in a partition."""

import os
from pathlib import Path
from re import Pattern

from .swift_coverage import (
    FileCoverageEntry,
    read_swift_codecov_json_per_file,
    should_skip_swift_cov_path,
)
from .swift_profile import swift_llvm_command

_SYNAPSE_IGNORED_PATHS = r"\.build|Tests/|Plugins/|.*\.pb\.swift|.*\.grpc\.swift"
_SYNAPSE_GENERATED_SUFFIXES = (".pb.swift", ".grpc.swift", ".generated.swift")


def swift_synapse_coverage_arguments(root: Path) -> list[str]:
    """Apply the standard Synapse Swift runner's source selection to both exports."""
    configured = os.environ.get("COVERAGE_SOURCES", "Sources")
    roots = (
        root / directory.strip()
        for directory in configured.split(",")
        if directory.strip()
    )
    sources = sorted(
        {
            str(path)
            for directory in roots
            for path in directory.rglob("*.swift")
            if path.is_file() and not path.name.endswith(_SYNAPSE_GENERATED_SUFFIXES)
        }
    )
    if not sources:
        raise ValueError("No Swift source files found in COVERAGE_SOURCES")
    return [f"--ignore-filename-regex={_SYNAPSE_IGNORED_PATHS}", *sources]


def validate_swift_counters(
    binary_args: list[str], output: Path, excludes: list[Pattern[str]], timeout: int
) -> None:
    """Reject LLVM's unsigned wraparound and retain the line-level export."""
    raw = swift_llvm_command(
        [
            "llvm-cov",
            "export",
            "--format=lcov",
            "--skip-functions",
            "--skip-branches",
            *binary_args,
        ],
        timeout,
    )
    _ = output.write_bytes(raw)
    include = False
    for line in raw.decode().splitlines():
        if line.startswith("SF:"):
            include = not should_skip_swift_cov_path(line[3:], excludes)
        if (
            include
            and line.startswith("DA:")
            and not 0 <= int(line.split(",")[1]) < 2**63
        ):
            raise ValueError("LLVM reported a wrapped Swift coverage counter")


def partition_swift_coverage(
    binary_args: list[str], output: Path, excludes: list[Pattern[str]], timeout: int
) -> list[FileCoverageEntry]:
    """Apply the existing gate's project filename exclusions to the full bundle union."""
    summary = output / "coverage.json"
    _ = summary.write_bytes(
        swift_llvm_command(
            ["llvm-cov", "export", "--summary-only", *binary_args], timeout
        )
    )
    files = read_swift_codecov_json_per_file(summary, excludes)
    if not files or len(files) != len({file.filename for file in files}):
        raise ValueError("LLVM returned an empty or duplicate Swift coverage mapping")
    if not sum(file.lines_total for file in files):
        raise ValueError("LLVM returned no executable Swift lines")
    validate_swift_counters(binary_args, output / "coverage.lcov", excludes, timeout)
    return files
