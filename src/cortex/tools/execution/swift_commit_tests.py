"""Apply the ordered Commit test and coverage policy to SwiftPM candidates."""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable
from contextvars import ContextVar
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from cortex.services.framework_adapters.base import FrameworkAdapter, TestResult
from cortex.services.framework_adapters.swift_adapter import SwiftAdapter
from cortex.services.framework_adapters.swift_test_files import SwiftTestFiles
from cortex.tools.execution.pre_commit_final_tree import StagedCandidate
from cortex.tools.execution.pre_commit_workspace import mark_worker_uncertain
from cortex.tools.execution.swift_changed_lines import (
    SWIFT_CHANGED_LINE_THRESHOLD,
    SwiftLineCoverage,
    measure_swift_changed_lines,
    staged_production_lines,
)
from cortex.tools.execution.swift_test_impact import (
    analyze_swift_test_impact,
    swift_preflight_base,
)

logger = logging.getLogger(__name__)


class SwiftSelectionVerdict(BaseModel):
    """Compact receipt for a passed SwiftPM selection with verified line counts."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    selected_tests_passed: int = Field(gt=0)
    executable_changed_lines: int = Field(ge=0)
    covered_changed_lines: int = Field(ge=0)
    selected_files: tuple[str, ...] = Field(default=(), strict=False)

    def passed(self) -> bool:
        """A verified empty denominator is valid and carries zero counts."""
        return (
            self.covered_changed_lines <= self.executable_changed_lines
            and self.covered_changed_lines * 100
            >= self.executable_changed_lines * SWIFT_CHANGED_LINE_THRESHOLD
        )

    def report(self) -> dict[str, object]:
        """Retain the verified selection across worker and Git recovery results."""
        result: dict[str, object] = {
            "test_scope": "selected_tests",
            "coverage_scope": "changed_production_lines",
            "swift_selection_verdict": self.model_dump(mode="json"),
        }
        if self.selected_files:
            result["swift_selected_test_files"] = list(self.selected_files)
        return result


class SwiftCommitTests:
    """Resolve one staged SwiftPM test pass and retain its actual execution scope."""

    def __init__(
        self, root: Path, candidate: StagedCandidate | None, *, base: str | None = None
    ) -> None:
        self.root = root
        self.candidate = candidate
        self.base = candidate.head if candidate is not None else base
        self.impact = analyze_swift_test_impact(root, candidate, base=base)
        self.impact.log_for(candidate)
        self.selected = False
        self.selected_files: tuple[str, ...] = ()
        self.coverage: SwiftLineCoverage | None = None
        self.verdict: SwiftSelectionVerdict | None = None
        self.fallback: str | None = None

    def run(
        self, adapter: FrameworkAdapter, timeout: int, full: Callable[[], TestResult]
    ) -> TestResult:
        """Fall back on unavailable evidence and keep measured failures terminal."""
        if isinstance(adapter, SwiftAdapter) and self.impact.proposed_test_targets:
            try:
                result = self._run_selected(adapter, timeout)
                if result is not None:
                    return result
                self.fallback = (
                    "SwiftPM test inventory or coverage evidence is unavailable"
                )
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                self.fallback = str(exc)
            logger.info("Using the full SwiftPM suite: %s", self.fallback)
        return full()

    def _run_selected(self, adapter: SwiftAdapter, timeout: int) -> TestResult | None:
        targets = self.impact.proposed_test_targets
        changed = {}
        run = None
        if self.impact.test_only and self.base is not None:
            files = SwiftTestFiles(base=self.base, paths=self.impact.test_files)
            run = adapter.run_test_file_selection(targets, timeout, files)
        if run is None and self.candidate is not None:
            changed = staged_production_lines(
                self.root, self.candidate, self.impact.production_files
            )
            run = adapter.run_instrumented_selection(targets, timeout, tuple(changed))
        if run is None:
            return None
        self.selected_files = run.selected_files
        tests = run.tests
        if tests.execution_uncertain:
            mark_worker_uncertain()
            tests.success = False
        if not tests.success or tests.errors:
            self.selected = True
            return tests
        if tests.tests_passed < 1 or tests.tests_failed:
            return None
        coverage = measure_swift_changed_lines(self.root, changed, run.coverage_views)
        return self._record_selected_coverage(tests, coverage)

    def _record_selected_coverage(
        self, tests: TestResult, coverage: SwiftLineCoverage
    ) -> TestResult:
        self.selected = True
        self.coverage = coverage
        if not coverage.passed():
            tests.success = False
            tests.errors.append(
                f"Covered {coverage.covered} of {coverage.executable} changed executable lines."
                + f" The commit requires at least {SWIFT_CHANGED_LINE_THRESHOLD}%."
            )
            return tests
        self.verdict = SwiftSelectionVerdict(
            selected_tests_passed=tests.tests_passed,
            executable_changed_lines=coverage.executable,
            covered_changed_lines=coverage.covered,
            selected_files=self.selected_files,
        )
        return tests

    def report(self) -> dict[str, object]:
        """Publish the decision, the actual test scope, and any uncovered locations."""
        result: dict[str, object] = {
            "swift_test_impact": self.impact.model_dump(mode="json")
        }
        if self.fallback is not None:
            result["swift_selection_fallback"] = self.fallback
        if self.selected:
            result.update(
                test_scope="selected_tests", coverage_scope="changed_production_lines"
            )
        if self.selected_files:
            result["swift_selected_test_files"] = list(self.selected_files)
        if self.coverage is not None:
            result["changed_line_coverage"] = self.coverage.model_dump(mode="json")
        if self.verdict is not None:
            result.update(self.verdict.report())
        return result


class SwiftPreflightTests:
    """Try the same native selection for test-only changes before staging."""

    def __init__(self) -> None:
        self.selection: SwiftCommitTests | None = None

    def run(
        self, adapter: SwiftAdapter, timeout: int, full: Callable[[], TestResult]
    ) -> TestResult:
        root = adapter.project_root.resolve()
        try:
            base = swift_preflight_base(root)
        except (OSError, ValueError, subprocess.SubprocessError):
            return full()
        self.selection = SwiftCommitTests(root, None, base=base)
        if not self.selection.impact.test_only:
            return full()
        return self.selection.run(adapter, timeout, full)

    def report(self) -> dict[str, object]:
        """Mark a file or target selection as distinct from full-suite proof."""
        if self.selection is None or not self.selection.selected:
            return {}
        return {**self.selection.report(), "full_suite_validated": False}


swift_preflight_tests: ContextVar[SwiftPreflightTests | None] = ContextVar(
    "swift_preflight_tests", default=None
)


def ordered_coverage_supported(adapter: FrameworkAdapter, language: str) -> bool:
    """Reflect the coverage capability of the full-suite backend."""
    if isinstance(adapter, SwiftAdapter):
        return adapter.has_package_swift()
    return language not in {"csharp", "go", "java", "kotlin", "rust"}
