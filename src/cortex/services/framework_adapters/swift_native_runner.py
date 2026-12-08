# cspell:words libexec getconf NSIRD iokit
"""SwiftPM's native Swift Testing runner with private worker storage on macOS."""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory

from .swift_native_events import (
    SWIFT_EVENT_STREAM_VERSION,
    SwiftPartitionEvidenceError,
    swift_discovery_parameters,
)
from .swift_test_instrumented import swift_test_inventory
from .swift_test_process import SwiftTestTimeout, run_timed_swift_test


class SwiftPartitionInterrupted(RuntimeError):
    """A native executable died by signal and teardown cannot be certified."""


class SwiftPartitionTestFailure(ValueError):
    """A process reported test failures before coverage could be accepted."""

    def __init__(self, message: str, passed: int, failed: int) -> None:
        super().__init__(message)
        self.passed = passed
        self.failed = failed


@dataclass(frozen=True)
class SwiftNativeToolchain:
    """The same helper and framework search paths used by the active SwiftPM."""

    helper: Path
    platform: Path
    replacement_root: Path

    @classmethod
    def discover(cls) -> SwiftNativeToolchain:
        swift = Path(_read_command(["xcrun", "--find", "swift"]))
        helper = swift.parent.parent / "libexec/swift/pm/swiftpm-testing-helper"
        platform = Path(
            _read_command(["xcrun", "--sdk", "macosx", "--show-sdk-platform-path"])
        )
        darwin_temp = Path(_read_command(["getconf", "DARWIN_USER_TEMP_DIR"]))
        frameworks = platform / "Developer/Library/Frameworks"
        if not helper.is_file() or not frameworks.is_dir():
            raise ValueError("The active SwiftPM native test runner is unavailable")
        return cls(helper, platform, (darwin_temp / "TemporaryItems").resolve())

    def arguments(self, helper: Path, binary: Path) -> list[str]:
        """Set the framework search paths after sandbox-exec strips DYLD variables."""
        framework = self.platform / "Developer/Library/Frameworks"
        libraries = f"{self.platform / 'Developer/usr/lib'}:{binary.parents[3]}"
        return [
            "/usr/bin/env",
            f"DYLD_FRAMEWORK_PATH={framework}",
            f"DYLD_LIBRARY_PATH={libraries}",
            str(helper),
            "--test-bundle-path",
            str(binary),
            str(binary),
            "--testing-library",
            "swift-testing",
        ]

    def swift_test_arguments(  # noqa: PLR0913
        self,
        worker: SwiftNativeWorker,
        binary: Path,
        included: frozenset[str],
        available: frozenset[str],
        events: Path,
    ) -> list[str]:
        """Build the native Swift Testing invocation for one worker product."""
        return [
            *worker.prefix(),
            *self.arguments(worker.helper, binary),
            "--no-parallel",
            *swift_native_selection(included, available),
            "--event-stream-output-path",
            str(events),
            "--event-stream-version",
            SWIFT_EVENT_STREAM_VERSION,
        ]


def _read_command(argv: list[str]) -> str:
    output = subprocess.check_output(argv, encoding="utf-8", timeout=10).strip()
    if not output.startswith("/") or len(output.splitlines()) != 1:
        raise ValueError("Cannot identify the active SwiftPM toolchain")
    return output


@dataclass(frozen=True)
class SwiftNativeWorker:
    """One helper alias and unique writable root, reused across its products."""

    root: Path
    helper: Path
    policy: Path | None

    @classmethod
    def prepare(
        cls, root: Path, toolchain: SwiftNativeToolchain, *, isolated: bool
    ) -> SwiftNativeWorker:
        root.mkdir()
        if not isolated:
            return cls(root, toolchain.helper, None)
        helper = root / root.name
        helper.symlink_to(toolchain.helper)
        (root / "tmp").mkdir()
        (root / "fixtures").mkdir()
        policy = root / "worker.sb"
        _write_policy(policy, toolchain.replacement_root, helper.name)
        return cls(root, helper, policy)

    def prefix(self) -> list[str]:
        if self.policy is None:
            return []
        return [
            "/usr/bin/sandbox-exec",
            "-f",
            str(self.policy),
            "-D",
            f"LANE={self.root}",
            "-D",
            f"SIBLINGS={self.root.parent}",
        ]

    def env(self, directory: Path) -> dict[str, str]:
        overrides = {"LLVM_PROFILE_FILE": str(directory / "%m_%p.profraw")}
        if self.policy is not None:
            temporary = str(self.root / "tmp")
            overrides.update(
                TMPDIR=temporary,
                TMP=temporary,
                TEMP=temporary,
                CORTEX_SWIFT_TEST_WORKER_ROOT=str(self.root / "fixtures"),
            )
        return overrides


def _write_policy(path: Path, replacements: Path, alias: str) -> None:
    # AI: Foundation ignores TMPDIR for atomic replacement on the system volume.
    # The helper's distinct process name confines that namespace to one worker.
    own = rf"^{re.escape(str(replacements))}/NSIRD_{alias}_[A-Za-z0-9]+(/|$)"
    policy = f"""(version 1)
(allow default)
(deny network*)
(deny iokit-open)
(deny ipc-posix-shm*)
(deny ipc-posix-sem*)
(deny file-write*)
(deny file-read-data
    (subpath (param "SIBLINGS"))
    (subpath {json.dumps(str(replacements))}))
(allow file-write* file-read-data (subpath (param "LANE")) (regex #"{own}"))
(allow file-write* (literal "/dev/null"))
(deny file-read* file-write* (regex #"[.]metallib$"))
"""
    _ = path.write_text(policy, encoding="utf-8")


def run_swift_native(
    root: Path, command: list[str], timeout: int, env: dict[str, str]
) -> subprocess.CompletedProcess[bytes]:
    """Use the same bounded runner cancellation as normal SwiftPM tests."""
    return run_timed_swift_test(command, root, timeout, {**os.environ, **env})


SwiftNativeCommand = Callable[
    [Path, list[str], int, dict[str, str]], subprocess.CompletedProcess[bytes]
]


@dataclass(frozen=True)
class SwiftNativeInventory:
    """Associate native IDs with parameter flags from body-free discovery."""

    ids: frozenset[str]
    parameterized: frozenset[str]


def discover_native_inventory(
    toolchain: SwiftNativeToolchain,
    root: Path,
    binary: Path,
    env: dict[str, str],
    timeout: int,
    launch: SwiftNativeCommand | None = None,
) -> SwiftNativeInventory:
    """List exact IDs and cross-check the Swift Testing declaration records."""
    with TemporaryDirectory(prefix="cortex-swift-discovery-") as directory:
        events = Path(directory).resolve() / "declarations.jsonl"
        argv = [
            *toolchain.arguments(toolchain.helper, binary),
            "--list-tests",
            "--event-stream-output-path",
            str(events),
            "--event-stream-version",
            SWIFT_EVENT_STREAM_VERSION,
        ]
        result = (launch or run_swift_native)(root, argv, timeout, env)
        if result.returncode:
            raise ValueError(f"Native SwiftPM discovery failed for {binary.name}")
        if not events.is_file():
            raise ValueError(f"Missing Swift Testing declarations for {binary.name}")
        ids = swift_test_inventory(result.stdout.decode())
        return SwiftNativeInventory(ids, swift_discovery_parameters(events, ids))


def swift_native_selection(
    included: frozenset[str], available: frozenset[str]
) -> list[str]:
    """Select the smallest exact filter without exceeding the exec argument limit."""
    if included == available:
        return []
    excluded = available - included
    flag, names = (
        ("--filter", included)
        if len(included) <= len(excluded)
        else ("--skip", excluded)
    )
    expression = "^(?:" + "|".join(map(re.escape, sorted(names))) + ")(?:/|$)"
    if len(expression.encode()) > 64 * 1024:
        raise ValueError(
            "The SwiftPM test partition is too large for the native runner"
        )
    return [flag, expression]


def raise_swift_partition_error(errors: list[Exception]) -> None:
    """Keep test failures and uncertain teardown terminal across all workers."""
    # AI: One unprovable lane cannot mask a failure or unconfirmed teardown in another.
    for error in errors:
        if isinstance(error, SwiftPartitionInterrupted) or (
            isinstance(error, SwiftTestTimeout) and not error.verified
        ):
            raise error
    failures = [
        error for error in errors if isinstance(error, SwiftPartitionTestFailure)
    ]
    if failures:
        raise SwiftPartitionTestFailure(
            "\n".join(map(str, failures)),
            sum(error.passed for error in failures),
            sum(error.failed for error in failures),
        )
    for error in errors:
        if not isinstance(error, SwiftPartitionEvidenceError):
            raise error
    if errors:
        raise errors[0]


def run_logged_swift_native(
    root: Path,
    output: Path,
    argv: list[str],
    timeout: int,
    env: dict[str, str],
    launch: SwiftNativeCommand | None = None,
) -> subprocess.CompletedProcess[str]:
    """Keep per-product diagnostics and report native cancellation consistently."""
    try:
        result = (launch or run_swift_native)(root, argv, timeout, env)
    except SwiftTestTimeout as exc:
        _ = (output / "timeout.log").write_text(str(exc))
        raise
    stdout = result.stdout.decode(errors="replace")
    stderr = result.stderr.decode(errors="replace")
    _ = (output / "stdout.log").write_text(stdout)
    _ = (output / "stderr.log").write_text(stderr)
    return subprocess.CompletedProcess(argv, result.returncode, stdout, stderr)
