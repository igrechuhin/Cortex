"""Prepare a verified SwiftPM test selection and isolate its coverage output."""

import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import BaseModel

from .base import TestResult
from .swift_coverage import default_profdata_path, find_package_tests_executable
from .test_selection import is_swift_test_id, validate_swift_test_filter

_MODULE = re.compile(r"[A-Za-z_][A-Za-z_0-9]*")
_SKIPPED_TEST = re.compile(
    r"^[ \t]*(?:[^\w\s][ \t]+)?(?:Test|Suite) .+ skipped"
    + r"(?:\.| \(\d+(?:\.\d+)? seconds?\)\.|:[^\r\n]+)$",
    re.MULTILINE,
)


class InstrumentedSwiftTests(BaseModel):
    """Selected test result and its fresh LLVM source line views."""

    tests: TestResult
    coverage_views: dict[str, str] | None = None
    selected_files: tuple[str, ...] = ()


def swift_target_filter(targets: tuple[str, ...]) -> str:
    """Recognize only exact SwiftPM module names with an unambiguous regex."""
    if not targets or any(_MODULE.fullmatch(target) is None for target in targets):
        raise ValueError("Unsupported SwiftPM test module name")
    expression = "^(?:" + "|".join(targets) + r")\."
    validate_swift_test_filter(expression, is_package=True)
    return expression


def selected_inventory_count(output: str, targets: tuple[str, ...]) -> int:
    """Confirm every proposed module has runnable tests in the instrumented build."""
    names = swift_test_inventory(output)
    modules = {name.partition(".")[0] for name in names}
    if set(targets) - modules:
        raise ValueError("Incomplete SwiftPM test inventory")
    return sum(name.partition(".")[0] in targets for name in names)


def swift_test_inventory(output: str) -> frozenset[str]:
    """Validate exact, unique case identifiers from SwiftPM discovery."""
    names = output.splitlines()
    if not names or any(not is_swift_test_id(name) for name in names):
        raise ValueError("Invalid SwiftPM test inventory")
    if len(set(names)) != len(names):
        raise ValueError("Ambiguous SwiftPM test inventory")
    return frozenset(names)


def fresh_swift_selection(
    root: Path,
    bin_path: Path,
    run: Callable[[], TestResult],
    inventory: Callable[[], int],
    targets: tuple[str, ...],
    sources: tuple[str, ...],
) -> InstrumentedSwiftTests | None:
    """Use only the binaries and coverage from this selected SwiftPM command."""
    root = root.resolve()
    build = root / ".build"
    bin_path = bin_path.resolve()
    if build.is_symlink() or not bin_path.is_relative_to(build):
        raise ValueError("Unsupported SwiftPM coverage directory")
    result = _run_without_previous_coverage(root, bin_path, run)
    if not result.success or result.execution_uncertain:
        return InstrumentedSwiftTests(tests=result)
    if result.skipped_tests or _SKIPPED_TEST.search(result.output):
        return None
    objects = _coverage_objects(bin_path, targets)
    if not objects:
        return None
    profile = default_profdata_path(bin_path) if sources else None
    artifacts = [*objects, profile] if profile is not None else objects
    if not _inventory_matches(artifacts, inventory, result.tests_run):
        return None
    views = (
        swift_coverage_views(root, profile, objects, sources, 120) if profile else {}
    )
    return InstrumentedSwiftTests(tests=result, coverage_views=views)


def _inventory_matches(
    artifacts: list[Path], inventory: Callable[[], int], case_count: int
) -> bool:
    before = tuple(map(_artifact_identity, artifacts))
    return case_count == inventory() and before == tuple(
        map(_artifact_identity, artifacts)
    )


def _run_without_previous_coverage(
    root: Path, bin_path: Path, run: Callable[[], TestResult]
) -> TestResult:
    directory = bin_path / "codecov"
    if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
        raise ValueError("Unsupported SwiftPM coverage directory")
    with TemporaryDirectory(dir=bin_path if bin_path.is_dir() else root) as temporary:
        if directory.is_dir():
            _ = directory.rename(Path(temporary) / "previous")
        return run()


def _coverage_objects(bin_path: Path, targets: tuple[str, ...]) -> list[Path]:
    objects: list[Path] = []
    for target in targets:
        bundle = bin_path / f"{target}.xctest"
        executable = bundle / "Contents" / "MacOS" / target
        if not executable.is_file():
            executable = bundle / target
        if executable.is_file() and executable.resolve().is_relative_to(bin_path):
            objects.append(executable)
    if len(objects) == len(targets):
        return objects
    if len(tuple(bin_path.glob("*.xctest"))) == 1:
        if executable := find_package_tests_executable(bin_path):
            if executable.resolve().is_relative_to(bin_path):
                return [executable]
    return []


def _artifact_identity(path: Path) -> tuple[int, int, int, int, int]:
    if path.resolve() != path or not path.is_file():
        raise ValueError("No fresh SwiftPM artifact at the expected path")
    stamp = path.stat()
    return (
        stamp.st_dev,
        stamp.st_ino,
        stamp.st_size,
        stamp.st_mtime_ns,
        stamp.st_ctime_ns,
    )


def swift_coverage_views(
    root: Path,
    profile: Path,
    objects: list[Path],
    sources: tuple[str, ...],
    timeout: int,
) -> dict[str, str] | None:
    """Render native per-line counts for the existing staged coverage policy."""
    arguments = _swift_coverage_arguments(profile, objects)
    paths = tuple(str(root.resolve() / name) for name in sources)
    if not _validate_swift_lcov(root, arguments, paths, timeout):
        return None
    command = _swift_show_command(arguments)
    views: dict[str, str] = {}
    for name, path in zip(sources, paths, strict=True):
        result = subprocess.run(
            [*command, path],
            cwd=root,
            capture_output=True,
            timeout=timeout,
        )
        if result.returncode or result.stderr or not result.stdout:
            return None
        views[name] = result.stdout.decode()
    return views


def _swift_show_command(arguments: list[str]) -> list[str]:
    return [
        *_swift_coverage_tool(),
        "show",
        "--format=text",
        "--show-line-counts",
        "--show-instantiations=false",
        "--show-expansions=false",
        "--use-color=false",
        *arguments,
    ]


def _validate_swift_lcov(
    root: Path, arguments: list[str], paths: tuple[str, ...], timeout: int
) -> bool:
    # AI: The text view abbreviates wrapped LLVM counters, which can look like
    # valid line hits. Validate the exact unsigned values before reading it.
    result = subprocess.run(
        [
            *_swift_coverage_tool(),
            "export",
            "--format=lcov",
            "--skip-functions",
            "--skip-branches",
            *arguments,
            *paths,
        ],
        cwd=root,
        capture_output=True,
        timeout=timeout,
    )
    return (
        not result.returncode
        and not result.stderr
        and _valid_lcov_lines(result.stdout, frozenset(path.encode() for path in paths))
    )


def _valid_lcov_lines(raw: bytes, paths: frozenset[bytes]) -> bool:
    seen: set[bytes] = set()
    active = False
    for row in raw.splitlines():
        if row.startswith(b"SF:"):
            name = row[3:]
            if active or name in seen:
                return False
            seen.add(name)
            active = True
        elif row.startswith(b"DA:"):
            fields = row[3:].split(b",", 2)
            if len(fields) < 2 or not active:
                return False
            line, count = fields[:2]
            if not line.isdigit() or not count.isdigit():
                return False
            if int(line) <= 0 or int(count) >= 2**63:
                return False
        elif row == b"end_of_record":
            if not active:
                return False
            active = False
    return not active and frozenset(seen) == paths


def _swift_coverage_tool() -> list[str]:
    return ["xcrun", "llvm-cov"] if sys.platform == "darwin" else ["llvm-cov"]


def _swift_coverage_arguments(profile: Path, objects: list[Path]) -> list[str]:
    # AI: SwiftPM's package JSON can omit separate test bundles. Ask LLVM
    # for its native line counts from the actual selected binaries.
    return [
        f"--instr-profile={profile}",
        *(f"--object={path}" for path in objects[1:]),
        str(objects[0]),
    ]
