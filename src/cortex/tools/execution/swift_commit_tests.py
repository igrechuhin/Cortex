"""Apply the ordered Commit test and coverage policy to SwiftPM candidates."""

from __future__ import annotations

import logging
import subprocess
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from cortex.services.framework_adapters.base import FrameworkAdapter, TestResult
from cortex.services.framework_adapters.swift_adapter import SwiftAdapter
from cortex.tools.execution.pre_commit_final_tree import StagedCandidate
from cortex.tools.execution.pre_commit_workspace import mark_worker_uncertain
from cortex.tools.execution.swift_changed_lines import (
    SWIFT_CHANGED_LINE_THRESHOLD,
    SwiftLineCoverage,
    measure_swift_changed_lines,
    staged_production_lines,
)
from cortex.tools.execution.swift_test_impact import analyze_swift_test_impact

logger = logging.getLogger(__name__)


class SwiftSelectionVerdict(BaseModel):
    """Compact receipt for a passed SwiftPM selection with verified line counts."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    selected_tests_passed: int = Field(gt=0)
    executable_changed_lines: int = Field(ge=0)
    covered_changed_lines: int = Field(ge=0)

    def passed(self) -> bool:
        """A verified empty denominator is valid and carries zero counts."""
        return (
            self.covered_changed_lines <= self.executable_changed_lines
            and self.covered_changed_lines * 100
            >= self.executable_changed_lines * SWIFT_CHANGED_LINE_THRESHOLD
        )


class SwiftCommitTests:
    """Resolve one staged SwiftPM test pass and retain its actual execution scope."""

    def __init__(self, root: Path, candidate: StagedCandidate) -> None:
        self.root = root
        self.candidate = candidate
        self.impact = analyze_swift_test_impact(root, candidate)
        self.impact.log_for(candidate)
        self.selected = False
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
        changed = staged_production_lines(
            self.root, self.candidate, self.impact.production_files
        )
        run = adapter.run_instrumented_selection(
            self.impact.proposed_test_targets, timeout, tuple(changed)
        )
        if run is None:
            return None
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
        if self.coverage is not None:
            result["changed_line_coverage"] = self.coverage.model_dump(mode="json")
        if self.verdict is not None:
            result["swift_selection_verdict"] = self.verdict.model_dump(mode="json")
        return result


def ordered_coverage_supported(adapter: FrameworkAdapter, language: str) -> bool:
    """Reflect the coverage capability of the full-suite backend."""
    if isinstance(adapter, SwiftAdapter):
        return adapter.has_package_swift()
    return language not in {"csharp", "go", "java", "kotlin", "rust"}
