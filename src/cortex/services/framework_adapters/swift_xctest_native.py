"""Exclusive Apple XCTest execution and exact case evidence for mixed SwiftPM builds."""

import re
from pathlib import Path

from .swift_native_events import SwiftNativeCases

_XCTEST_ID = re.compile(r"(?:\w+\.)+\w+/\w+")
_CASE = re.compile(r"Test Case '-\[(?P<suite>[\w.]+) (?P<method>\w+)\]' (?P<event>.+)")
_TERMINAL = re.compile(r"(?P<status>passed|skipped) \(\d+(?:\.\d+)? seconds?\)\.")
_GRAND_TOTAL = re.compile(
    r"^Test Suite 'Selected tests' passed[^\r\n]*\r?\n"
    + r"[ \t]+Executed (?P<total>\d+) tests?, with "
    + r"(?:(?P<skipped>\d+) tests? skipped and )?0 failures? \(0 unexpected\)",
    re.MULTILINE,
)


def is_native_xctest_id(identifier: str) -> bool:
    """Identify SwiftPM's unambiguous XCTest specifier shape."""
    return _XCTEST_ID.fullmatch(identifier) is not None


def xctest_arguments(binary: Path, expected: frozenset[str]) -> list[str]:
    """Select only the declared methods, even inside a mixed test bundle."""
    if not expected or not all(map(is_native_xctest_id, expected)):
        raise ValueError("Invalid XCTest method specifier")
    specifiers = ",".join(sorted(expected))
    if len(specifiers.encode()) > 64 * 1024:
        raise ValueError("XCTest inventory exceeds the native argument limit")
    # AI: '-XCTest All' also executes Swift Testing cases in a mixed bundle.
    return ["/usr/bin/xcrun", "xctest", "-XCTest", specifiers, str(binary.parents[2])]


def verify_xctest_output(
    output: str, expected: frozenset[str], expected_skips: frozenset[str]
) -> SwiftNativeCases:
    """Require one ordered pair of case events and a matching terminal total."""
    started: set[str] = set()
    completed: dict[str, str] = {}
    for line in output.splitlines():
        if line.startswith("Test Case '"):
            _record_xctest_case(line, expected, started, completed)
        if line.endswith("Test run started."):
            raise ValueError("Swift Testing ran inside the exclusive XCTest process")
    passed = frozenset(case for case, status in completed.items() if status == "passed")
    skipped = frozenset(completed) - passed
    totals = list(_GRAND_TOTAL.finditer(output))
    if (
        completed.keys() != expected
        or skipped != expected_skips
        or len(totals) != 1
        or int(totals[0]["total"]) != len(expected)
        or int(totals[0]["skipped"] or 0) != len(skipped)
    ):
        raise ValueError("XCTest outcomes or skips differ from the reviewed inventory")
    return SwiftNativeCases(
        passed=passed, skipped=skipped, known_issues={}, intervals={}
    )


def _record_xctest_case(
    line: str, expected: frozenset[str], started: set[str], completed: dict[str, str]
) -> None:
    event = _CASE.fullmatch(line)
    if event is None:
        raise ValueError("Unrecognized XCTest case event")
    identifier = f"{event['suite']}/{event['method']}"
    if identifier not in expected:
        raise ValueError(f"XCTest executed an unselected method: {identifier}")
    if event["event"] == "started." and identifier not in started:
        started.add(identifier)
        return
    terminal = _TERMINAL.fullmatch(event["event"])
    if terminal and identifier in started and identifier not in completed:
        completed[identifier] = terminal["status"]
        return
    raise ValueError(
        f"XCTest reported an invalid or unordered outcome for {identifier}"
    )
