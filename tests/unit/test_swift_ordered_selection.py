"""Verify the standard authorized worker's SwiftPM selection and fallback."""

import json
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from cortex.services.framework_adapters.base import TestResult as AdapterTestResult
from cortex.services.framework_adapters.swift_test_instrumented import (
    InstrumentedSwiftTests,
    fresh_swift_selection,
    selected_inventory_count,
    swift_target_filter,
)
from cortex.tools.execution import pre_commit_worker
from cortex.tools.execution.pre_commit_durable_commit import OrderedCommitRequest
from cortex.tools.execution.pre_commit_final_tree import capture_staged_candidate
from cortex.tools.execution.pre_commit_ordered_receipt import CommitInputs, read_receipt
from cortex.tools.execution.pre_commit_process import build_worker_cmd
from cortex.tools.execution.swift_changed_lines import staged_production_lines
from cortex.tools.execution.swift_commit_tests import SwiftSelectionVerdict
from tests.unit.test_swift_test_impact import (
    make_swift_package,
    stub_ordered_swift_checks,
)

_CORE = "Sources/Core/Active/Core.swift"


@pytest.fixture
def swift_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return make_swift_package(tmp_path, monkeypatch)


def _result(
    coverage: float | None = None, *, failed: bool = False
) -> AdapterTestResult:
    return AdapterTestResult(
        success=not failed,
        tests_run=1,
        tests_passed=int(not failed),
        tests_failed=int(failed),
        pass_rate=float(not failed),
        coverage=coverage,
        output="worker fixture",
        errors=["A selected test failed"] if failed else [],
    )


def _stage(root: Path, name: str, data: bytes) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_bytes(data)
    _ = subprocess.check_output(["git", "add", "--", name], cwd=root)


def _coverage(root: Path, covered: int, scenario: str) -> dict[str, str]:
    if scenario == "missing":
        return {}
    rows: list[str] = []
    for line, source in enumerate((root / _CORE).read_text().splitlines(), 1):
        count = "" if scenario == "empty" else str(int(line <= covered))
        rows.append(f"{line}|{count}|{source}")
    if scenario == "invalid":
        _ = rows.pop()
    return {_CORE: "\n".join(rows)}


def _authorize_worker(
    root: Path, adapter: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, MagicMock]:
    request = OrderedCommitRequest(
        candidate=capture_staged_candidate(root),
        message="Controlled fixture",
        deadline=time.time() + 90,
        run_id="123456789abc",
    )
    inputs = CommitInputs(sources="a" * 64, products="b" * 64)
    monkeypatch.setattr(
        OrderedCommitRequest, "observe_inputs", MagicMock(return_value=inputs)
    )
    commit = MagicMock(return_value="0" * 40)
    monkeypatch.setattr(OrderedCommitRequest, "commit", commit)
    markdown = {"status": "success", "files_with_errors": 0}
    monkeypatch.setattr(
        pre_commit_worker, "run_markdown_lint", MagicMock(return_value=markdown)
    )
    adapter.run_tests.return_value = _result(0.90)
    output = root.parent / "ordered-result.json"
    command = build_worker_cmd(root, output, [], 900, 0.90, False, True)
    authorization = f"--authorized-commit={request.model_dump_json()}"
    args = [*command[2:], "--ordered-gate", "commit", authorization]
    monkeypatch.setattr(sys, "argv", args)
    return output, commit


def _configure_selection_fixture(
    swift_package: Path, monkeypatch: pytest.MonkeyPatch, scenario: str, covered: int
) -> MagicMock:
    text = b"\0binary" if scenario == "binary" else b"line\n" * 100
    _stage(swift_package, _CORE, text)
    _stage(swift_package, "Tests/FeatureTests/FeatureTests.swift", b"// test edit\n")
    if scenario == "unknown":
        _stage(swift_package, "Tests/SharedFixture.json", b"{}\n")
    adapter = stub_ordered_swift_checks(swift_package, monkeypatch)
    coverage = _coverage(swift_package, covered, scenario)
    adapter.run_instrumented_selection.return_value = InstrumentedSwiftTests(
        tests=_result(failed=scenario == "failed"), coverage_views=coverage
    )
    return adapter


def _assert_verified_selection_receipt(output: Path) -> None:
    receipt = read_receipt(output)
    assert receipt is not None
    assert isinstance(receipt.verdict, SwiftSelectionVerdict)
    assert receipt.verdict.passed()


@pytest.mark.parametrize(
    ("scenario", "covered", "selected", "committed"),
    [
        ("threshold", 95, True, True),
        ("threshold", 94, True, False),
        ("failed", 100, True, False),
        ("empty", 0, True, True),
        ("invalid", 100, False, True),
        ("missing", 100, False, True),
        ("binary", 100, False, True),
        ("unknown", 100, False, True),
    ],
)
def test_authorized_swift_ordered_commit_policy(
    swift_package: Path,
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
    covered: int,
    selected: bool,
    committed: bool,
) -> None:
    adapter = _configure_selection_fixture(
        swift_package, monkeypatch, scenario, covered
    )
    output, commit = _authorize_worker(swift_package, adapter, monkeypatch)

    pre_commit_worker.main()
    result = json.loads(output.read_text())["result"]

    assert result["full_suite_validated"] is (committed and not selected)
    assert commit.call_count == int(committed)
    assert adapter.run_tests.call_count == int(not selected)
    if selected:
        assert result["test_scope"] == "selected_tests"
        if committed:
            _assert_verified_selection_receipt(output)
        elif scenario == "threshold":
            assert result["changed_line_coverage"]["uncovered"] == {
                _CORE: list(range(95, 101))
            }
    else:
        assert adapter.run_tests.call_args.kwargs["coverage_threshold"] == 0.90
    if scenario in {"binary", "unknown"}:
        adapter.run_instrumented_selection.assert_not_called()


@pytest.mark.parametrize(("skips", "failed"), [(0, False), (1, False), (0, True)])
def test_ordered_commit_uses_file_verdict_without_global_coverage(
    swift_package: Path, monkeypatch: pytest.MonkeyPatch, skips: int, failed: bool
) -> None:
    paths = tuple(f"Tests/FeatureTests/Case{index}.swift" for index in range(5))
    for path in paths:
        _stage(swift_package, path, b"// staged test change\n")
    adapter = stub_ordered_swift_checks(swift_package, monkeypatch)
    adapter.run_test_file_selection.return_value = InstrumentedSwiftTests(
        tests=_result(failed=failed).model_copy(
            update={"skipped_tests": skips, "tests_run": skips + 1}
        ),
        selected_files=paths,
    )
    output, commit = _authorize_worker(swift_package, adapter, monkeypatch)

    pre_commit_worker.main()

    result = json.loads(output.read_text())["result"]
    assert result["swift_selected_test_files"] == list(paths)
    assert result["full_suite_validated"] is False
    assert commit.call_count == int(not failed)
    adapter.run_instrumented_selection.assert_not_called()
    adapter.run_tests.assert_not_called()
    _, _, selection = adapter.run_test_file_selection.call_args.args
    assert set(selection.paths) == set(paths)
    if not failed:
        _assert_verified_selection_receipt(output)


def test_full_swiftpm_fallback_requires_project_coverage(
    swift_package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stage(swift_package, "Unknown.json", b"{}\n")
    adapter = stub_ordered_swift_checks(swift_package, monkeypatch)
    output, commit = _authorize_worker(swift_package, adapter, monkeypatch)
    adapter.run_tests.return_value = _result(0.89)
    with pytest.raises(SystemExit) as exc:
        pre_commit_worker.main()
    assert exc.value.code == 1
    assert json.loads(output.read_text())["status"] == "error"
    commit.assert_not_called()


def test_selected_receipt_retries_only_git_after_a_finalization_failure(
    swift_package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stage(swift_package, _CORE, b"line\n" * 100)
    adapter = stub_ordered_swift_checks(swift_package, monkeypatch)
    adapter.run_instrumented_selection.return_value = InstrumentedSwiftTests(
        tests=_result(), coverage_views=_coverage(swift_package, 95, "threshold")
    )
    output, commit = _authorize_worker(swift_package, adapter, monkeypatch)
    commit.side_effect = [OSError("fixture Git failure"), "0" * 40]
    with pytest.raises(SystemExit):
        pre_commit_worker.main()
    before = read_receipt(output)
    assert before is not None and before.commit_sha is None
    assert isinstance(before.verdict, SwiftSelectionVerdict)
    args = sys.argv[:-1]
    raw = sys.argv[-1].removeprefix("--authorized-commit=")
    original = OrderedCommitRequest.model_validate_json(raw)
    retry = original.model_copy(update={"recovery": True})
    monkeypatch.setattr(
        sys, "argv", [*args, f"--authorized-commit={retry.model_dump_json()}"]
    )

    pre_commit_worker.main()

    result = json.loads(output.read_text())["result"]
    assert result["reused_ordered_verification"] is True
    assert result["full_suite_validated"] is False
    assert commit.call_count == 2
    adapter.run_instrumented_selection.assert_called_once()
    adapter.run_tests.assert_not_called()


def test_native_selection_inventory_requires_each_exact_module() -> None:
    targets = ("CoreTests", "FeatureTests")
    assert swift_target_filter(targets) == r"^(?:CoreTests|FeatureTests)\."
    assert (
        selected_inventory_count(
            "CoreTests.Suite/Nested/test()\nFeatureTests.topLevelTest()", targets
        )
        == 2
    )
    with pytest.raises(ValueError, match="Incomplete"):
        _ = selected_inventory_count("CoreTests.Suite/test", targets)


def test_production_line_numbers_come_from_the_staged_tree(swift_package: Path) -> None:
    _stage(swift_package, _CORE, b"// test fixture\nlet exactlyStaged = 1\n")
    candidate = capture_staged_candidate(swift_package)
    _ = (swift_package / _CORE).write_text("// unstaged\n" * 4)

    assert staged_production_lines(swift_package, candidate, (_CORE,)) == {
        _CORE: frozenset({2})
    }


def test_fresh_selection_ignores_prior_profiles_and_checks_observed_count(
    tmp_path: Path,
) -> None:
    bin_path = tmp_path / ".build" / "debug"
    codecov = bin_path / "codecov"
    codecov.mkdir(parents=True)
    binary = bin_path / "CoreTests.xctest" / "Contents" / "MacOS" / "CoreTests"
    binary.parent.mkdir(parents=True)
    _ = binary.write_bytes(b"instrumented binary for this inventory")
    stale = codecov / "default.profdata"
    _ = stale.write_bytes(b"from the previous candidate")

    def execute() -> AdapterTestResult:
        assert not stale.exists()
        return _result()

    run = fresh_swift_selection(
        tmp_path, bin_path, execute, lambda: 1, ("CoreTests",), ()
    )
    assert run is not None and run.tests.success and run.coverage_views == {}
    assert (
        fresh_swift_selection(
            tmp_path, bin_path, execute, lambda: 2, ("CoreTests",), ()
        )
        is None
    )


def test_fresh_selection_rejects_skips_and_binary_replacement(tmp_path: Path) -> None:
    bin_path = tmp_path / ".build" / "debug"
    binary = bin_path / "CoreTests.xctest" / "Contents" / "MacOS" / "CoreTests"
    binary.parent.mkdir(parents=True)
    _ = binary.write_bytes(b"instrumented binary")

    def execute_with_skip() -> AdapterTestResult:
        return _result().model_copy(
            update={"output": "◇ Test testDoesNotRun() skipped."}
        )

    assert (
        fresh_swift_selection(
            tmp_path, bin_path, execute_with_skip, lambda: 1, ("CoreTests",), ()
        )
        is None
    )

    def inventory_with_replacement() -> int:
        _ = binary.write_bytes(b"different binary")
        return 1

    assert (
        fresh_swift_selection(
            tmp_path, bin_path, _result, inventory_with_replacement, ("CoreTests",), ()
        )
        is None
    )


def test_selected_swift_inventory_follows_the_build_on_a_cold_checkout(
    tmp_path: Path,
) -> None:
    bin_path = tmp_path / ".build" / "debug"
    bundle = bin_path / "CoreTests.xctest" / "Contents" / "MacOS" / "CoreTests"

    def build_and_run() -> AdapterTestResult:
        bundle.parent.mkdir(parents=True)
        _ = bundle.write_bytes(b"binary from this selection")
        return _result()

    def inventory() -> int:
        assert bundle.is_file()
        return 1

    selected = fresh_swift_selection(
        tmp_path, bin_path, build_and_run, inventory, ("CoreTests",), ()
    )
    assert selected is not None and selected.tests.success
