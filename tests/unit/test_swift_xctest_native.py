"""XCTest must preserve exact methods and expected skips in the exclusive lane."""

import subprocess
from pathlib import Path

import pytest

from cortex.config.swift_parallel_config import SwiftParallelConfig
from cortex.services.framework_adapters.swift_partition_build import (
    discover_swiftpm_inventory,
)
from cortex.services.framework_adapters.swift_partition_plan import partition_swift_ids
from cortex.services.framework_adapters.swift_xctest_native import (
    verify_xctest_output,
    xctest_arguments,
)

_PASS = "MixedTests.NativeCase/testPass"
_SKIP = "MixedTests.NativeCase/testSkip"
_XCTEST = frozenset((_PASS, _SKIP))
_TRANSCRIPT = """Test Case '-[MixedTests.NativeCase testPass]' started.
Test Case '-[MixedTests.NativeCase testPass]' passed (0.001 seconds).
Test Case '-[MixedTests.NativeCase testSkip]' started.
Test Case '-[MixedTests.NativeCase testSkip]' skipped (0.003 seconds).
Test Suite 'Selected tests' passed at 2026-12-07 20:00:00.000.
    Executed 2 tests, with 1 test skipped and 0 failures (0 unexpected) in 0.004 seconds
"""


def test_swift_xctest_exact_methods_include_the_expected_skip() -> None:
    cases = verify_xctest_output(_TRANSCRIPT, _XCTEST, frozenset((_SKIP,)))
    assert cases.passed == {_PASS}
    assert cases.skipped == {_SKIP}


@pytest.mark.parametrize(
    "output",
    [
        _TRANSCRIPT.replace("testSkip]' skipped", "testPass]' skipped"),
        _TRANSCRIPT.replace("1 test skipped and ", ""),
        _TRANSCRIPT + "◇ Test run started.\n",
    ],
)
def test_swift_xctest_never_certifies_incomplete_or_mixed_evidence(output: str) -> None:
    with pytest.raises(ValueError):
        _ = verify_xctest_output(output, _XCTEST, frozenset((_SKIP,)))


def test_swift_xctest_stays_exclusive_despite_worker_timing(tmp_path: Path) -> None:
    first = "MixedTests.SwiftCase/first()"
    second = "MixedTests.SwiftCase/second()"
    policy = SwiftParallelConfig(seconds_by_test={_PASS: 3.0, first: 2.0, second: 1.0})
    plan = partition_swift_ids(_XCTEST | {first, second}, policy, _XCTEST)
    assert plan.exclusive == _XCTEST
    assert plan.workers == (frozenset((first,)), frozenset((second,)))
    bundle = tmp_path / "MixedTests.xctest"
    binary = bundle / "Contents" / "MacOS" / "MixedTests"
    assert xctest_arguments(binary, _XCTEST) == [
        "/usr/bin/xcrun",
        "xctest",
        "-XCTest",
        f"{_PASS},{_SKIP}",
        str(bundle),
    ]


def test_swift_xctest_inventory_requires_stock_xctest_discovery() -> None:
    swift_test = "MixedTests.SwiftWitness/testRuns()"
    xctest_list = f"{_PASS}\n{_SKIP}\n"

    def discover(
        args: list[str], _timeout: int, _env: dict[str, str]
    ) -> subprocess.CompletedProcess[str]:
        assert args[0] == "test" and "--skip-build" in args
        output = xctest_list
        if "--disable-swift-testing" not in args:
            output = f"{_PASS}\n{_SKIP}\n{swift_test}\n"
        return subprocess.CompletedProcess(args, 0, output, "")

    full, xctest = discover_swiftpm_inventory(discover, 15, {})
    assert xctest == _XCTEST and full == _XCTEST | {swift_test}
    xctest_list = f"{_PASS}\n"
    with pytest.raises(ValueError, match="inventory differs"):
        _ = discover_swiftpm_inventory(discover, 15, {})
