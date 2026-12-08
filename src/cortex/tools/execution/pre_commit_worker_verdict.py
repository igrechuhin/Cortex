"""Validate detached Commit worker reports before Git finalization."""

from typing import cast

from pydantic import BaseModel, ConfigDict, Field

from cortex.tools.execution.pre_commit_descriptive_names import DESCRIPTIVE_NAMES_CHECK
from cortex.tools.execution.pre_commit_documentation import (
    DOCUMENTATION_ONLY,
    NOT_APPLICABLE,
    DocumentationCommitVerdict,
)
from cortex.tools.execution.pre_commit_final_tree import FinalSwiftResult
from cortex.tools.execution.pre_commit_ordered import OrderedGate, ordered_gate
from cortex.tools.execution.swift_commit_tests import SwiftSelectionVerdict


class _TestChecks(BaseModel):
    model_config = ConfigDict(strict=True)
    success: bool
    tests_passed: int
    tests_failed: int
    coverage: float | None


class _WorkerResult(BaseModel):
    language: str
    status: str
    success: bool
    results: dict[str, object]
    checks_performed: list[str]
    commit_scope: str | None = None
    documentation_paths: tuple[str, ...] = ()
    test_filter: str | None = None
    full_suite_validated: bool | None = None
    coverage_supported: bool | None = None
    test_scope: str | None = None
    coverage_scope: str | None = None
    swift_selection_verdict: SwiftSelectionVerdict | None = None
    reused_test_evidence: object = None
    skipped_checks: list[str] = Field(default_factory=list)


class _DocumentationCheck(BaseModel):
    model_config = ConfigDict(strict=True)
    success: bool
    errors: list[str]


_DOCUMENTATION_CHECKS = frozenset(
    {
        DESCRIPTIVE_NAMES_CHECK,
        "markdown",
        "spelling",
        "static_parity",
        "docs",
        "candidate",
    }
)
_REQUIRED = frozenset(
    {
        "fix_errors",
        "quality",
        "format",
        "synapse_format",
        "synapse_lint",
        "spelling",
        "type_check",
        "tests",
    }
)


def _verified_checks(result: _WorkerResult, *, ordered: bool) -> bool:
    required = _REQUIRED
    if ordered:
        required |= {"static_parity", "build_parity", "docs", "markdown", "candidate"}
    return not result.skipped_checks and required <= set(result.checks_performed)


def parse_worker_verdict(
    payload: dict[str, object], threshold: float, *, standard: bool = False
) -> FinalSwiftResult:
    """Translate an untrimmed authenticated full SwiftPM worker verdict."""
    ordered = ordered_gate.get() is OrderedGate.COMMIT
    result = _WorkerResult.model_validate(payload.get("result"))
    tests = _checked_worker(payload, result, standard=standard, ordered=ordered)
    if result.swift_selection_verdict is not None or (
        ordered and result.full_suite_validated is not True
    ):
        raise ValueError("The full-gate worker did not complete the full suite")
    return _full_verdict(result, tests, threshold, coverage_required=not standard)


def parse_ordered_worker_verdict(
    payload: dict[str, object],
    threshold: float,
    *,
    documentation_paths: tuple[str, ...] = (),
) -> FinalSwiftResult | SwiftSelectionVerdict | DocumentationCommitVerdict:
    """Accept an ordered test verdict or a proven documentation candidate."""
    result = _WorkerResult.model_validate(payload.get("result"))
    if result.commit_scope == DOCUMENTATION_ONLY:
        return _documentation_verdict(payload, result, documentation_paths)
    tests = _checked_worker(payload, result, standard=True, ordered=True)
    if selection := result.swift_selection_verdict:
        _check_swift_selection(result, tests, selection)
        return selection
    if result.full_suite_validated is not True:
        raise ValueError("The ordered worker has no complete test verdict")
    swiftpm = result.language == "swift" and result.coverage_supported is not False
    return _full_verdict(
        result,
        tests,
        max(threshold, 0.90) if swiftpm else threshold,
        coverage_required=swiftpm,
    )


def _check_swift_selection(
    result: _WorkerResult, tests: _TestChecks, selection: SwiftSelectionVerdict
) -> None:
    if (
        result.language != "swift"
        or result.full_suite_validated is not False
        or result.coverage_supported is not True
        or result.test_scope != "selected_tests"
        or result.coverage_scope != "changed_production_lines"
        or result.test_filter is not None
        or result.reused_test_evidence is not None
        or not tests.success
        or tests.tests_failed
        or tests.tests_passed != selection.selected_tests_passed
        or tests.coverage is not None
    ):
        raise ValueError("Inconsistent ordered SwiftPM selection evidence")


def _documentation_verdict(
    payload: dict[str, object], result: _WorkerResult, expected: tuple[str, ...]
) -> DocumentationCommitVerdict:
    if (
        not expected
        or result.documentation_paths != expected
        or not _markdown_passed(payload)
        or result.status != "success"
        or not result.success
        or frozenset(result.results) != _DOCUMENTATION_CHECKS
        or sorted(result.checks_performed) != sorted(_DOCUMENTATION_CHECKS)
        or result.skipped_checks
        or result.full_suite_validated is not False
        or result.test_scope != NOT_APPLICABLE
        or result.coverage_scope != NOT_APPLICABLE
        or result.coverage_supported is not None
        or result.test_filter is not None
        or result.reused_test_evidence is not None
        or result.swift_selection_verdict is not None
    ):
        raise ValueError("Incomplete ordered documentation evidence")
    for raw_check in result.results.values():
        check = _DocumentationCheck.model_validate(raw_check)
        if not check.success or check.errors:
            raise ValueError("An ordered documentation check failed")
    return DocumentationCommitVerdict(documentation_paths=expected)


def _markdown_passed(payload: dict[str, object]) -> bool:
    raw = payload.get("markdown_result")
    md = cast(dict[str, object], raw) if isinstance(raw, dict) else {}
    return md.get("status") == "success" and md.get("files_with_errors") == 0


def _checked_worker(
    payload: dict[str, object], result: _WorkerResult, *, standard: bool, ordered: bool
) -> _TestChecks:
    tests = _TestChecks.model_validate(result.results.get("tests"))
    if (
        not _markdown_passed(payload)
        or result.commit_scope is not None
        or result.documentation_paths
        or result.status != "success"
        or not result.success
        or (result.language != "swift" and not standard)
        or not _verified_checks(result, ordered=ordered)
    ):
        raise ValueError("Final Swift worker did not pass every required check")
    return tests


def _full_verdict(
    result: _WorkerResult,
    tests: _TestChecks,
    threshold: float,
    *,
    coverage_required: bool,
) -> FinalSwiftResult:
    return FinalSwiftResult(
        checks_passed=tests.success,
        full_suite=result.test_filter is None
        and result.full_suite_validated is not False,
        reused_tests=result.reused_test_evidence is not None,
        tests_executed=tests.tests_passed + tests.tests_failed,
        tests_failed=tests.tests_failed,
        coverage=tests.coverage,
        coverage_required=coverage_required,
        required_coverage=threshold,
    )
