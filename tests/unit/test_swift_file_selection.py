"""Exercise the Swift source guard against the compiler's real syntax ranges."""

import json
import shutil
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from cortex.services.framework_adapters.swift_native_events import read_swift_discovery
from cortex.services.framework_adapters.swift_test_files import (
    SWIFT_PARSE_TIMEOUT_SECONDS,
    has_local_test_changes,
)
from cortex.tools.execution.swift_commit_tests import SwiftPreflightTests
from tests.unit.test_swift_test_impact import (
    make_swift_package,
    stub_ordered_swift_checks,
)

# Each comparison parses both revisions, including cold frontend startup.
_COMPARE_TIMEOUT = 2 * SWIFT_PARSE_TIMEOUT_SECONDS + 10

_SWIFT = b"""import Testing

extension ProfileTests {
    @Test
    func changedTest() {
        #expect(localValue() == 1)
    }

    private func localValue() -> Int {
        return 1
    }
}
"""


@pytest.mark.timeout(_COMPARE_TIMEOUT)
@pytest.mark.skipif(
    shutil.which("swiftc") is None, reason="requires the Swift frontend"
)
@pytest.mark.parametrize(
    ("before", "after", "local"),
    [
        (b"== 1", b"== 2", True),
        (b"return 1", b"return 2", True),
        (b"private func", b"func", False),
        (b"import Testing", b"import XCTest", False),
    ],
)
def test_only_compiler_identified_bodies_allow_file_selection(
    before: bytes, after: bytes, local: bool
) -> None:
    assert (
        has_local_test_changes(
            _SWIFT, _SWIFT.replace(before, after), frozenset({"changedTest()"})
        )
        is local
    )


@pytest.mark.timeout(_COMPARE_TIMEOUT)
@pytest.mark.skipif(
    shutil.which("swiftc") is None, reason="requires the Swift frontend"
)
def test_private_helper_with_shared_caller_expands_scope() -> None:
    source = _SWIFT.replace(
        b"    private func localValue",
        b"    func shared() -> Int { localValue() }\n\n    private func localValue",
    )
    assert not has_local_test_changes(
        source, source.replace(b"return 1", b"return 2"), frozenset({"changedTest()"})
    )


def test_swift_parse_timeout_propagates_to_target_fallback() -> None:
    timeout = subprocess.TimeoutExpired("swiftc", SWIFT_PARSE_TIMEOUT_SECONDS)
    with patch("subprocess.run", side_effect=timeout) as run:
        with pytest.raises(subprocess.TimeoutExpired):
            _ = has_local_test_changes(
                _SWIFT, _SWIFT.replace(b"== 1", b"== 2"), frozenset({"changedTest()"})
            )

    run.assert_called_once()
    assert run.call_args.kwargs["timeout"] == SWIFT_PARSE_TIMEOUT_SECONDS > 10


def test_filename_only_discovery_cannot_prove_source_ownership(tmp_path: Path) -> None:
    case = "ProfileTests.ProfileExamples/changedTest()"
    path = tmp_path / "declarations.jsonl"
    _ = path.write_text(
        json.dumps(
            {
                "kind": "test",
                "version": "6.4.0",
                "payload": {
                    "kind": "function",
                    "id": f"{case}/Examples.swift:4:6",
                    "isParameterized": False,
                    "sourceLocation": {"fileID": "ProfileTests/Examples.swift"},
                },
            }
        )
        + "\n"
    )

    inventory = read_swift_discovery(path, frozenset({case}))

    assert inventory.ids == {case}
    assert inventory.sources == {}


def test_standalone_preflight_classifies_unstaged_tests_and_mixed_production(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_swift_package(tmp_path, monkeypatch).resolve()
    adapter = stub_ordered_swift_checks(root, monkeypatch)
    adapter.run_test_file_selection.return_value = None
    test = root / "Tests/FeatureTests/FeatureTests.swift"
    _ = test.write_bytes(_SWIFT)
    preflight = SwiftPreflightTests()

    _ = preflight.run(adapter, 90, adapter.run_tests)

    adapter.run_test_file_selection.assert_called_once()
    _, _, selection = adapter.run_test_file_selection.call_args.args
    assert selection.paths == {"Tests/FeatureTests/FeatureTests.swift": "FeatureTests"}
    adapter.run_tests.assert_called_once()
    adapter.run_test_file_selection.reset_mock()
    _ = (root / "Sources/Core/Active/Core.swift").write_text("let production = true\n")

    _ = preflight.run(adapter, 90, adapter.run_tests)

    adapter.run_test_file_selection.assert_not_called()
    assert adapter.run_tests.call_count == 2
