# cspell:words Xllvm instrprof
"""Build and verify the complete mixed SwiftPM inventory before native execution."""

import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .swift_native_runner import (
    SwiftNativeCommand,
    SwiftNativeToolchain,
    discover_native_inventory,
)
from .swift_test_instrumented import swift_test_inventory
from .swift_xctest_native import is_native_xctest_id

_ATOMIC_COUNTERS = (
    "-Xswiftc",
    "-Xllvm",
    "-Xswiftc",
    "-instrprof-atomic-counter-update-all",
)

_SwiftCommand = Callable[
    [list[str], int, dict[str, str]], subprocess.CompletedProcess[str]
]


@dataclass(frozen=True)
class SwiftPartitionBuild:
    """All native bundle declarations proven equal to standard SwiftPM discovery."""

    toolchain: SwiftNativeToolchain
    binaries: dict[str, Path]
    discovered: frozenset[str]
    build_seconds: float
    parameterized: frozenset[str]
    xctest: frozenset[str] = frozenset()
    test_sources: dict[str, str] = field(default_factory=dict[str, str])


def _check_command(result: subprocess.CompletedProcess[str], stage: str) -> str:
    if result.returncode:
        output = result.stderr + "\n" + result.stdout
        errors = "\n".join(line for line in output.splitlines() if "error:" in line)
        detail = (errors or output)[-2000:]
        raise ValueError(f"SwiftPM {stage} failed: {detail}")
    return result.stdout


def prepare_swift_partition(
    root: Path,
    swift: _SwiftCommand,
    timeout: int,
    env: dict[str, str],
    *,
    atomic_coverage: bool = False,
    launch: SwiftNativeCommand | None = None,
) -> SwiftPartitionBuild:
    """Build once and prove both native inventories before running any test body."""
    toolchain = SwiftNativeToolchain.discover()
    prepare_env = {**env, "LLVM_PROFILE_FILE": os.devnull}
    build_seconds = _build_tests(swift, timeout, prepare_env, atomic_coverage)
    raw = _check_command(
        swift(["build", "--show-bin-path"], timeout, prepare_env), "show-bin-path"
    )
    bin_path = Path(raw.strip()).resolve()
    if not bin_path.is_relative_to(root.resolve() / ".build") or not bin_path.is_dir():
        raise ValueError("Unsupported SwiftPM binary directory")
    standard, xctest = discover_swiftpm_inventory(swift, timeout, prepare_env)
    binaries, parameterized, test_sources = _discover_bundles(
        root, bin_path, toolchain, standard, xctest, prepare_env, timeout, launch
    )
    return SwiftPartitionBuild(
        toolchain,
        binaries,
        standard,
        build_seconds,
        parameterized,
        xctest,
        test_sources,
    )


def _build_tests(
    swift: _SwiftCommand, timeout: int, env: dict[str, str], atomic_coverage: bool
) -> float:
    start = time.monotonic()
    args = ["build", "--build-tests", "--enable-code-coverage"]
    # AI: Non-atomic increments can wrap derived LLVM counters under Swift concurrency.
    if atomic_coverage:
        args.extend(_ATOMIC_COUNTERS)
    _ = _check_command(swift(args, timeout, env), "build")
    return time.monotonic() - start


def discover_swiftpm_inventory(
    swift: _SwiftCommand, timeout: int, env: dict[str, str]
) -> tuple[frozenset[str], frozenset[str]]:
    """Return the complete stock inventory and the exact exclusive XCTest IDs."""
    args = ["test", "--enable-code-coverage", "--skip-build"]
    stock = _check_command(swift([*args, "list"], timeout, env), "test discovery")
    standard = swift_test_inventory(stock)
    xctest = frozenset(filter(is_native_xctest_id, standard))
    if xctest:
        discovery = swift([*args, "--disable-swift-testing", "list"], timeout, env)
        witnessed = swift_test_inventory(_check_command(discovery, "XCTest discovery"))
        if witnessed != xctest:
            raise ValueError("Native XCTest inventory differs from SwiftPM discovery")
    return standard, xctest


def _discover_bundles(  # noqa: PLR0913
    root: Path,
    bin_path: Path,
    toolchain: SwiftNativeToolchain,
    standard: frozenset[str],
    xctest: frozenset[str],
    env: dict[str, str],
    timeout: int,
    launch: SwiftNativeCommand | None,
) -> tuple[dict[str, Path], frozenset[str], dict[str, str]]:
    swift_only = standard - xctest
    binaries: dict[str, Path] = {}
    parameterized: set[str] = set()
    sources: dict[str, str] = {}
    for product in sorted({case.partition(".")[0] for case in standard}):
        binary = _native_binary(bin_path, product)
        expected = frozenset(
            case for case in swift_only if case.startswith(product + ".")
        )
        binaries[product] = binary
        if not expected:
            continue
        actual = discover_native_inventory(
            toolchain, root, binary, env, timeout, launch
        )
        if actual.ids != expected:
            raise ValueError(f"Native Swift Testing inventory differs for {product}")
        parameterized.update(actual.parameterized)
        sources.update(actual.sources)
    return binaries, frozenset(parameterized), sources


def _native_binary(bin_path: Path, product: str) -> Path:
    binary = bin_path / f"{product}.xctest" / "Contents" / "MacOS" / product
    if binary.resolve() != binary or not binary.is_file():
        raise ValueError(f"Unsupported SwiftPM test bundle: {product}")
    return binary
