"""Verify the SwiftAdapter blocks bad parameter policy before test execution."""

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.services.framework_adapters import (
    swift_adapter,
    swift_native_runner,
    swift_partition_mixin,
)
from cortex.services.framework_adapters.swift_native_runner import SwiftNativeToolchain

PLAIN = "ProbeTests.Examples/regular()"
EXCLUSIVE = "ProbeTests.Examples/exclusive()"
PARAMETERIZED = "ProbeTests.Examples/table(first:second:)"
REMOVED = "ProbeTests.Examples/removed(value:)"


@dataclass
class _PartitionFixture:
    root: Path
    bin_dir: Path
    declarations: dict[str, bool] = field(
        default_factory=lambda: {PLAIN: False, EXCLUSIVE: False, PARAMETERIZED: True}
    )
    discovery_calls: list[list[str]] = field(default_factory=list[list[str]])

    def policy(self, counts: dict[str, int]) -> None:
        config = get_cortex_path(self.root, CortexResourceType.CONFIG)
        config.mkdir(parents=True, exist_ok=True)
        _ = (config / "swift_parallel.json").write_text(
            json.dumps(
                {
                    "seconds_by_test": {PLAIN: 1.0, PARAMETERIZED: 1.0},
                    "parameter_counts": counts,
                }
            )
        )

    def swift(
        self,
        args: list[str],
        timeout: int = 60,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        if args == ["build", "--build-tests", "--enable-code-coverage"]:
            output = ""
        elif args == ["build", "--show-bin-path"]:
            output = str(self.bin_dir)
        else:
            assert args == ["test", "--enable-code-coverage", "--skip-build", "list"]
            output = f"{PLAIN}\n{EXCLUSIVE}\n{PARAMETERIZED}\n"
        return subprocess.CompletedProcess(args, 0, output, "")

    def native(
        self, root: Path, command: list[str], timeout: int, env: dict[str, str]
    ) -> subprocess.CompletedProcess[bytes]:
        assert root == self.root and "--list-tests" in command
        assert env["LLVM_PROFILE_FILE"] == "/dev/null"
        self.discovery_calls.append(command)
        stream_path = Path(command[command.index("--event-stream-output-path") + 1])
        records = "".join(map(_declaration, self.declarations.items()))
        _ = stream_path.write_text(records)
        return subprocess.CompletedProcess(
            command, 0, f"{PLAIN}\n{EXCLUSIVE}\n{PARAMETERIZED}\n".encode(), b""
        )


def _declaration(entry: tuple[str, bool]) -> str:
    identifier, is_parameterized = entry
    return (
        json.dumps(
            {
                "kind": "test",
                "payload": {
                    "kind": "function",
                    "id": identifier + "/Examples.swift:4:6",
                    "isParameterized": is_parameterized,
                },
                "version": "6.4.0",
            }
        )
        + "\n"
    )


@pytest.fixture
def partition_fixture(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> _PartitionFixture:
    root = tmp_path.resolve()
    (root / "Package.swift").touch()
    bin_dir = root / ".build" / "debug"
    binary = bin_dir / "ProbeTests.xctest" / "Contents" / "MacOS" / "ProbeTests"
    binary.parent.mkdir(parents=True)
    binary.touch()
    fixture = _PartitionFixture(root, bin_dir)
    toolchain = SwiftNativeToolchain(root / "helper", root, root / "replacements")
    monkeypatch.setattr(SwiftNativeToolchain, "discover", lambda: toolchain)
    monkeypatch.setattr(swift_partition_mixin.sys, "platform", "darwin")
    monkeypatch.setattr(swift_partition_mixin.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(swift_native_runner, "run_swift_native", fixture.native)
    return fixture


@pytest.mark.parametrize(
    ("counts", "message", "identifier"),
    [
        ({}, "Missing SwiftPM parameter_counts", PARAMETERIZED),
        ({PLAIN: 4}, "Stale SwiftPM parameter_counts", PLAIN),
        ({REMOVED: 4}, "Stale SwiftPM parameter_counts", REMOVED),
    ],
)
def test_swift_partition_rejects_parameter_policy_before_test_bodies(
    partition_fixture: _PartitionFixture,
    monkeypatch: pytest.MonkeyPatch,
    counts: dict[str, int],
    message: str,
    identifier: str,
) -> None:
    partition_fixture.policy(counts)
    adapter = swift_adapter.SwiftAdapter(str(partition_fixture.root))
    monkeypatch.setattr(adapter, "_run_swift", partition_fixture.swift)
    result = adapter.run_tests(coverage_threshold=0.0)
    assert not result.success and result.tests_run == 0
    assert any(message in error and identifier in error for error in result.errors)
    assert len(partition_fixture.discovery_calls) == 1


def test_swift_partition_requires_exact_declarations(
    partition_fixture: _PartitionFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    partition_fixture.policy({PARAMETERIZED: 4})
    del partition_fixture.declarations[PARAMETERIZED]
    adapter = swift_adapter.SwiftAdapter(str(partition_fixture.root))
    monkeypatch.setattr(adapter, "_run_swift", partition_fixture.swift)
    result = adapter.run_tests(coverage_threshold=0.0)
    assert not result.success and result.tests_run == 0
    assert any(
        "declarations differ from native test IDs" in error and PARAMETERIZED in error
        for error in result.errors
    )
    assert len(partition_fixture.discovery_calls) == 1
