"""Regression tests for the ordered worker lane."""

import json
import sys
from argparse import Namespace
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import pytest

from cortex.core.execution_env import LocalExecutionEnvironment
from cortex.services.framework_adapters.base import (
    CheckResult,
    FrameworkAdapter,
    TestResult,
)
from cortex.services.framework_adapters.swift_adapter import SwiftAdapter
from cortex.tools.execution import pre_commit_ordered as ordered
from cortex.tools.execution import pre_commit_process, pre_commit_worker


def _check(name: str, seen: list[str], blocker: str) -> CheckResult:
    seen.append(name)
    return CheckResult(check_type=name, success=name != blocker, output=name)


_ORDER = [
    "format",
    "synapse_format",
    "synapse_lint",
    "markdown",
    "spelling",
    "quality",
    "static_parity",
    "docs",
    "fix_errors",
    "type_check",
    "build_parity",
    "tests",
]


class _RecordedChecks:
    def __init__(self, blocker: str) -> None:
        self.blocker = blocker
        self.seen: list[str] = []

    def check(self, name: str) -> CheckResult:
        return _check(name, self.seen, self.blocker)

    def last_argument(self, *args: object) -> CheckResult:
        return self.check(str(args[-1]))

    def markdown(self, _: str) -> dict[str, object]:
        self.seen.append("markdown")
        return {"status": "error" if self.blocker == "markdown" else "success"}

    def tests(self, *_: object) -> TestResult:
        self.seen.append("tests")
        return TestResult(
            success=self.blocker != "tests",
            tests_run=1,
            tests_passed=1,
            tests_failed=0,
            pass_rate=1.0,
            coverage=0.95,
            output="test output",
            errors=[],
        )

    def stub(self, name: str) -> MagicMock:
        def record(*_: object, **_kwargs: object) -> CheckResult:
            return self.check(name)

        return MagicMock(side_effect=record)

    def patch(
        self, monkeypatch: pytest.MonkeyPatch, keep: tuple[str, ...] = ()
    ) -> None:
        for func, name in (
            ("_format", "format"),
            ("execute_structural_quality", "quality"),
            ("_docs", "docs"),
            ("_lint", "fix_errors"),
        ):
            if func not in keep:
                monkeypatch.setattr(ordered, func, self.stub(name))
        monkeypatch.setattr(ordered, "_script", self.last_argument)
        monkeypatch.setattr(ordered, "_parity", self.last_argument)
        monkeypatch.setattr(ordered, "_staged_link_lint", MagicMock(return_value=None))
        if "_run_tests" not in keep:
            monkeypatch.setattr(ordered, "_run_tests", self.tests)


@pytest.fixture
def record_pass(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> MagicMock:
    def run(
        blocker: str, language: str = "swift"
    ) -> tuple[dict[str, object], list[str]]:
        recorded = _RecordedChecks(blocker)
        adapter = MagicMock(project_root=tmp_path)
        adapter.type_check.side_effect = lambda: recorded.check("type_check")
        recorded.patch(monkeypatch)
        monkeypatch.setattr(ordered, "capture_staged_candidate", MagicMock())
        result, _ = ordered.run_ordered_worker_pass(
            Namespace(project_root=str(tmp_path), timeout=300, coverage_threshold=0.90),
            ordered.OrderedGate.COMMIT,
            lambda _: (adapter, language),
            recorded.markdown,
        )
        return result, recorded.seen

    return MagicMock(side_effect=run)


@pytest.mark.parametrize("blocker", _ORDER)
def test_first_blocker_stops_remaining_checks(
    record_pass: MagicMock, blocker: str
) -> None:
    result, seen = record_pass(blocker)
    assert seen == _ORDER[: _ORDER.index(blocker) + 1]
    assert result["status"] == "error"
    assert result["first_blocking_check"] == blocker
    assert result["full_suite_validated"] is False


@pytest.mark.parametrize("language", ["swift", "python"])
def test_green_order_and_test_evidence(record_pass: MagicMock, language: str) -> None:
    result, seen = record_pass("", language)
    assert seen == _ORDER
    assert result["status"] == "success"
    assert result["full_suite_validated"] is True


def test_markdown_only_never_resolves_a_language_adapter(tmp_path: Path) -> None:
    resolve = MagicMock(side_effect=AssertionError("unexpected source checks"))
    markdown = MagicMock(return_value={"status": "success", "files_with_errors": 0})

    result, _ = ordered.run_ordered_worker_pass(
        Namespace(project_root=str(tmp_path)),
        ordered.OrderedGate.MARKDOWN,
        resolve,
        markdown,
    )

    assert result["checks_performed"] == ["markdown"]
    assert result["full_suite_validated"] is False
    resolve.assert_not_called()
    markdown.assert_called_once_with(str(tmp_path))


def _run_full_fixture(
    adapter: FrameworkAdapter,
    language: str,
    mode: ordered.OrderedGate = ordered.OrderedGate.FULL,
) -> dict[str, object]:
    markdown = MagicMock(return_value={"status": "success"})
    result, _ = ordered.run_ordered_worker_pass(
        Namespace(
            project_root=str(adapter.project_root),
            timeout=1234,
            coverage_threshold=0.93,
        ),
        mode,
        lambda _: (adapter, language),
        markdown,
    )
    return result


@pytest.mark.parametrize(
    "language,formatter,kwargs",
    [
        ("swift", "run_swift_format", {"check": True}),
        ("python", "check_python_format", {"stop_on_error": True}),
    ],
)
def test_ordered_source_checks_use_read_only_adapters(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    language: str,
    formatter: str,
    kwargs: dict[str, bool],
) -> None:
    recorded = _RecordedChecks("")
    recorded.patch(monkeypatch, ("_format", "_lint"))
    adapter = MagicMock(project_root=tmp_path, type_check=recorded.stub("type_check"))
    check_format = recorded.stub("format")
    check_lint = recorded.stub("lint")
    monkeypatch.setattr(ordered, formatter, check_format)
    monkeypatch.setattr(ordered, "check_python_lint", check_lint)

    result = _run_full_fixture(adapter, language)

    assert result["status"] == "success"
    check_format.assert_called_once_with(tmp_path, **kwargs)
    assert check_lint.call_count == (1 if language == "python" else 0)
    adapter.format_code.assert_not_called()
    adapter.lint_code.assert_not_called()


@pytest.mark.parametrize("mutates", [True, False])
def test_legacy_adapter_mutation_requires_new_pass(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mutates: bool,
) -> None:
    source = tmp_path / "untracked.js"
    _ = source.write_text("old")
    (tmp_path / "link.js").symlink_to(source)
    commands = MagicMock(side_effect=[b"head\n", b"?? untracked.js\0?? link.js\0"] * 4)
    monkeypatch.setattr(ordered.subprocess, "check_output", commands)
    recorded = _RecordedChecks("")
    recorded.patch(monkeypatch, ("_format", "_lint"))
    adapter = MagicMock(project_root=tmp_path, type_check=recorded.stub("type_check"))

    def format_source() -> CheckResult:
        if mutates:
            _ = source.write_text("new")
        return recorded.check("format")

    adapter.format_code.side_effect = format_source
    adapter.lint_code.side_effect = recorded.stub("lint")

    result = _run_full_fixture(adapter, "javascript")

    assert result["status"] == ("error" if mutates else "success")
    assert result.get("input_changed", False) is mutates
    assert adapter.lint_code.call_count == (0 if mutates else 1)
    assert ("tests" in recorded.seen) is not mutates


def test_stage_candidate_drift_stops_before_test_suite(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    recorded = _RecordedChecks("")
    adapter = MagicMock(project_root=tmp_path)
    adapter.type_check.side_effect = lambda: recorded.check("type_check")
    recorded.patch(monkeypatch)
    monkeypatch.setattr(
        ordered, "capture_staged_candidate", MagicMock(side_effect=["before", "after"])
    )

    results, _ = ordered.run_ordered_worker_pass(
        Namespace(project_root=str(tmp_path)),
        ordered.OrderedGate.COMMIT,
        lambda _: (adapter, "swift"),
        recorded.markdown,
    )

    assert results["first_blocking_check"] == "candidate"
    assert "tests" not in recorded.seen


def test_ordered_markdown_refuses_a_candidate_that_drifted_after_authorization(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    recorded = _RecordedChecks("markdown")
    recorded.patch(monkeypatch)
    authorized = ordered.StagedCandidate(
        root=str(tmp_path), head="head", index_hash="0" * 64, tree="1" * 40
    )
    observed = authorized.model_copy(update={"tree": "2" * 40})
    observe_candidate = MagicMock(return_value=observed)
    monkeypatch.setattr(ordered, "capture_staged_candidate", observe_candidate)
    check_links = MagicMock(return_value={"status": "error", "files_with_errors": 1})
    monkeypatch.setattr(ordered, "_staged_link_lint", check_links)

    with pytest.raises(ValueError, match="changed before ordered verification"):
        _ = ordered.run_ordered_worker_pass(
            Namespace(project_root=str(tmp_path)),
            ordered.OrderedGate.COMMIT,
            lambda _: (MagicMock(project_root=tmp_path), "swift"),
            recorded.markdown,
            candidate=authorized,
        )

    check_links.assert_not_called()
    observe_candidate.assert_called_once_with(tmp_path)


def test_ordered_tests_keep_the_existing_runner_and_budget(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    recorded = _RecordedChecks("")
    recorded.patch(monkeypatch, ("_run_tests",))
    adapter = MagicMock(project_root=tmp_path, type_check=recorded.stub("type_check"))
    adapter.run_tests.return_value = recorded.tests()

    result = _run_full_fixture(adapter, "swift")

    assert result["full_suite_validated"] is True
    assert adapter.run_tests.call_args.kwargs["timeout"] == 1234
    assert adapter.run_tests.call_args.kwargs["coverage_threshold"] == 0.93


@pytest.mark.parametrize("failing", [None, "timestamps", "roadmap_sync", "missing"])
def test_ordered_docs_stops_at_the_first_invalid_validation(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failing: str | None
) -> None:
    from cortex.tools.execution import pre_commit_docs_memory_helpers as docs

    if failing == "missing":
        replies = [None]
    else:
        replies = [{"valid": failing != key} for key in ("timestamps", "roadmap_sync")]
    validate = AsyncMock(side_effect=replies)
    consistency = AsyncMock(return_value=[])
    monkeypatch.setattr(docs, "run_single_validation", validate)
    monkeypatch.setattr(docs, "_roadmap_progress_consistency_violations", consistency)

    recorded = _RecordedChecks("")
    recorded.patch(monkeypatch, ("_docs",))
    monkeypatch.setattr(ordered, "capture_staged_candidate", MagicMock())
    adapter = MagicMock(project_root=tmp_path, type_check=recorded.stub("type_check"))

    result = _run_full_fixture(adapter, "swift", ordered.OrderedGate.COMMIT)

    assert result["success"] is (failing is None)
    assert validate.await_count == (1 if failing in {"timestamps", "missing"} else 2)
    assert consistency.await_count == (1 if failing is None else 0)


@pytest.mark.asyncio
@pytest.mark.parametrize("selection", [None, "test-filter"])
async def test_public_gate_dispatches_only_the_scoped_profile(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, selection: str | None
) -> None:
    from cortex.core.models import ModelDict
    from cortex.tools.execution import pre_commit_zero_arg_tools as public_gate

    config = (
        30,
        0.90,
        True,
        {"gate_intent": "markdown-only", "test_filter": selection},
    )
    monkeypatch.setattr(public_gate, "get_current_project_root", lambda: tmp_path)
    monkeypatch.setattr(
        public_gate, "_read_quality_gate_config", MagicMock(return_value=config)
    )

    async def spawn(*_: object) -> ModelDict:
        assert ordered.ordered_gate.get() is ordered.OrderedGate.MARKDOWN
        return {"preflight_passed": True, "checks_performed": ["markdown"]}

    worker = AsyncMock(side_effect=spawn)
    monkeypatch.setattr(public_gate, "_spawn_and_poll_phase_a", worker)

    result = await public_gate.run_quality_gate_inner(None, LocalExecutionEnvironment())

    assert result["preflight_passed"] is (selection is None)
    assert worker.await_count == (1 if selection is None else 0)
    assert ordered.ordered_gate.get() is None


def _stub_detached_adapter(
    monkeypatch: pytest.MonkeyPatch, root: Path, detected: bool
) -> _RecordedChecks:
    recorded = _RecordedChecks("")
    recorded.patch(monkeypatch)
    adapter = MagicMock(project_root=root, type_check=recorded.stub("type_check"))
    resolved = (
        (adapter, MagicMock(language="swift"))
        if detected
        else {"status": "error", "error": "Unsupported source language"}
    )
    ignored: list[str] = []
    for attr, value in (
        ("resolve_adapter_worker", resolved),
        ("worker_lease", nullcontext()),
        ("check_staged_gitignored", ignored),
        ("precommit_block_response", None),
        ("run_markdown_lint", {"status": "success"}),
    ):
        monkeypatch.setattr(pre_commit_worker, attr, MagicMock(return_value=value))
    return recorded


@pytest.mark.parametrize("detected", [True, False])
def test_ordered_detached_command_reaches_the_worker(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, detected: bool
) -> None:
    recorded = _stub_detached_adapter(monkeypatch, tmp_path, detected)
    spawn = MagicMock(return_value=1234)
    monkeypatch.setattr(pre_commit_process, "spawn_detached_process", spawn)
    with ordered.ordered_gate_scope(ordered.OrderedGate.FULL):
        path = pre_commit_process.spawn_detached_worker(
            tmp_path,
            [],
            1234,
            0.93,
            False,
            True,
            "ordered",
            LocalExecutionEnvironment(),
            quality_gate=True,
        )
    cmd = spawn.call_args.args[0]
    assert "--ordered-gate" in cmd
    monkeypatch.setattr(sys, "argv", cmd[2:])

    pre_commit_worker.main()
    result = json.loads(path.read_text())["result"]

    assert result["status"] == ("success" if detected else "error")
    assert ("tests" in recorded.seen) is detected


@pytest.mark.parametrize("failure", [None, "markdown", "docs"])
def test_ordered_docs_never_resolves_or_executes_a_source_runner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, failure: str | None
) -> None:
    resolve = MagicMock(side_effect=AssertionError("source checks reached docs scope"))
    docs = MagicMock(
        return_value=CheckResult(
            check_type="docs",
            success=failure != "docs",
            output="timestamps diagnostic",
        )
    )
    markdown = MagicMock(
        return_value={"status": "error" if failure == "markdown" else "success"}
    )
    monkeypatch.setattr(ordered, "_docs", docs)

    result, _ = ordered.run_ordered_worker_pass(
        Namespace(project_root=str(tmp_path)),
        ordered.OrderedGate.DOCS,
        resolve,
        markdown,
    )

    assert result["checks_performed"] == (
        ["markdown"] if failure == "markdown" else ["markdown", "docs"]
    )
    assert result["success"] is (failure is None)
    assert result["full_suite_validated"] is False
    resolve.assert_not_called()


@pytest.mark.parametrize(
    ("language", "coverage_supported"), [("python", True), ("go", False)]
)
def test_ordered_all_reports_effective_policy_and_runs_docs_before_builds(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    language: str,
    coverage_supported: bool,
) -> None:
    recorded = _RecordedChecks("")
    recorded.patch(monkeypatch)
    adapter = MagicMock(project_root=tmp_path, type_check=recorded.stub("type_check"))
    monkeypatch.setattr(ordered.subprocess, "check_output", MagicMock(return_value=b""))

    result = _run_full_fixture(adapter, language, ordered.OrderedGate.ALL)

    assert result["status"] == "success"
    assert result["coverage_supported"] is coverage_supported
    assert result["coverage_threshold"] == 0.93
    assert recorded.seen.index("docs") < recorded.seen.index("type_check")
    assert recorded.seen[-2:] == ["build_parity", "tests"]


@pytest.mark.parametrize("swiftpm", [False, True])
def test_ordered_swift_coverage_matches_the_actual_test_backend(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, swiftpm: bool
) -> None:
    if swiftpm:
        _ = (tmp_path / "Package.swift").write_text("// swift-tools-version: 6.0\n")
    adapter = SwiftAdapter(str(tmp_path))
    recorded = _RecordedChecks("")
    recorded.patch(monkeypatch, ("_run_tests",))
    monkeypatch.setattr(adapter, "type_check", recorded.stub("type_check"))
    measured = recorded.tests()
    measured.coverage = 0.95 if swiftpm else None
    monkeypatch.setattr(ordered, "_run_tests", MagicMock(return_value=measured))

    result = _run_full_fixture(adapter, "swift", ordered.OrderedGate.ALL)

    assert result["status"] == "success"
    assert result["full_suite_validated"] is True
    assert result["coverage_supported"] is swiftpm
    assert result["coverage_threshold"] == 0.93
