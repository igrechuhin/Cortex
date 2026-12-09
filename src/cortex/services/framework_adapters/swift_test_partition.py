"""One instrumented SwiftPM build, with audited cases assigned to private workers."""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from tempfile import mkdtemp

from cortex.config.swift_parallel_config import SwiftParallelConfig
from cortex.core.path_resolver import CortexResourceType, get_cortex_path

from .base import TestResult
from .python_adapter_parsing import build_test_errors
from .swift_coverage import (
    FileCoverageEntry,
    build_coverage_gaps,
    build_uncovered_files,
)
from .swift_native_events import (
    SwiftNativeCases,
    SwiftNativeExpectations,
    SwiftPartitionEvidenceError,
    record_swift_partition_outcomes,
    swift_native_failure_counts,
    verify_swift_events,
)
from .swift_native_runner import (
    SwiftNativeCommand,
    SwiftNativeWorker,
    SwiftPartitionInterrupted,
    SwiftPartitionTestFailure,
    raise_swift_partition_error,
    run_logged_swift_native,
    swift_native_selection,
)
from .swift_partition_build import SwiftPartitionBuild
from .swift_partition_coverage import (
    partition_swift_coverage,
    swift_synapse_coverage_arguments,
    validate_swift_counters,
)
from .swift_partition_plan import SwiftPartitionLanes, partition_swift_ids
from .swift_profile import merge_swift_profiles
from .swift_protected_run import SwiftProtectedRun
from .swift_test_diagnostics import (
    SwiftTestStatus,
    extract_swift_test_counts,
    interpret_swift_test_output,
)
from .swift_test_files import SwiftTestFiles
from .swift_test_instrumented import swift_coverage_views
from .swift_xctest_native import verify_xctest_output, xctest_arguments

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class _ProductResult:
    cases: SwiftNativeCases
    profiles: tuple[Path, ...]


@dataclass(frozen=True)
class SwiftPartitionResult:
    """Exact native results, with separate build, execution and coverage measurements."""

    output: Path
    cases: tuple[SwiftNativeCases, ...]
    coverage: list[FileCoverageEntry]
    views: dict[str, str] | None
    build_seconds: float
    test_seconds: float
    selected_files: tuple[str, ...] = ()

    def coverage_fraction(self) -> float | None:
        """Line coverage over the same production files as the full gate."""
        lines = sum(file.lines_total for file in self.coverage)
        return (
            sum(file.lines_covered for file in self.coverage) / lines if lines else None
        )


def partition_test_result(
    result: SwiftPartitionResult | TestResult, threshold: float
) -> TestResult:
    """Translate native inventory and coverage into the regular gate verdict."""
    if isinstance(result, TestResult):
        return result
    passed = sum(len(case.passed) for case in result.cases)
    skipped = sum(len(case.skipped) for case in result.cases)
    known = sum(sum(case.known_issues.values()) for case in result.cases)
    fraction = result.coverage_fraction()
    ok = passed > 0 and (
        threshold == 0.0 or (fraction is not None and fraction >= threshold)
    )
    errors = build_test_errors(ok, fraction, threshold)
    return TestResult(
        success=ok and not errors,
        tests_run=passed + skipped,
        tests_passed=passed,
        tests_failed=0,
        skipped_tests=skipped,
        pass_rate=1.0 if passed else 0.0,
        coverage=fraction,
        coverage_gaps=build_coverage_gaps(result.coverage, fraction, threshold),
        uncovered_files=build_uncovered_files(result.coverage),
        output=(
            f"SwiftPM native run: {passed} passed, {skipped} skipped, {known} known issues. "
            f"Build {result.build_seconds:.2f}s, tests {result.test_seconds:.2f}s. "
            f"Evidence: {result.output}"
        ),
        errors=errors,
    )


class SwiftTestPartition:
    """Uses distinct native processes with one explicit exclusive resource queue."""

    def __init__(
        self,
        root: Path,
        build: SwiftPartitionBuild,
        policy: SwiftParallelConfig,
        native_env: dict[str, str],
        timeout: int,
        protected: SwiftProtectedRun | None = None,
    ) -> None:
        self._root = root
        self._build = build
        self._policy = policy
        self._env = native_env
        self._protected = protected
        self._launch: SwiftNativeCommand | None = (
            protected.native if protected is not None else None
        )
        self._deadline = time.monotonic() + timeout

    def run(
        self,
        targets: tuple[str, ...] | None,
        sources: tuple[str, ...],
        excludes: list[re.Pattern[str]],
        files: SwiftTestFiles | None = None,
    ) -> SwiftPartitionResult:
        """Run the verified file selection or its conservative target expansion."""
        ids = self._selected_ids(targets)
        scoped = (
            self._file_ids(ids, files) if files is not None and files.paths else None
        )
        output, results, test_seconds = self._run_lanes(scoped or ids)
        cases = tuple(result.cases for result in results)
        if targets is not None and not sources:
            return SwiftPartitionResult(
                output,
                cases,
                [],
                {},
                self._build.build_seconds,
                test_seconds,
                tuple(sorted(files.paths)) if scoped and files is not None else (),
            )
        return self._coverage(
            output, results, cases, test_seconds, targets, sources, excludes
        )

    def _run_lanes(
        self, ids: frozenset[str]
    ) -> tuple[Path, list[_ProductResult], float]:
        lanes = self._plan(ids)
        log_dir = get_cortex_path(self._root, CortexResourceType.SESSION) / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        output = Path(mkdtemp(prefix="swift-partition-", dir=log_dir)).resolve()
        start = time.monotonic()
        _ = (output / "inventory.json").write_text(
            json.dumps(sorted(ids), indent=2) + "\n"
        )
        results = self._execute(output, lanes)
        test_seconds = time.monotonic() - start
        cases = tuple(result.cases for result in results)
        record_swift_partition_outcomes(output / "outcomes.json", ids, cases)
        self._record_timings(output, ids, lanes, test_seconds)
        return output, results, test_seconds

    def _file_ids(
        self, ids: frozenset[str], files: SwiftTestFiles
    ) -> frozenset[str] | None:
        try:
            if ids - self._build.test_sources.keys():
                raise ValueError("Some affected SwiftPM tests have no source locations")
            selected = files.select(self._root, self._build.test_sources)
            if not selected or not selected <= ids:
                raise ValueError(
                    "SwiftPM file selection is outside its target inventory"
                )
            return selected
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            logger.info("Expanding Swift test files to their affected targets: %s", exc)
            return None

    def _selected_ids(self, targets: tuple[str, ...] | None) -> frozenset[str]:
        discovered = self._build.discovered
        if targets is not None and not set(targets) <= self._build.binaries.keys():
            raise ValueError("Selected SwiftPM test products are missing")
        ids = (
            discovered
            if targets is None
            else frozenset(
                case for case in discovered if case.partition(".")[0] in targets
            )
        )
        if not ids:
            raise ValueError("There are no selected SwiftPM tests")
        stale_counts = self._policy.parameter_counts.keys() - self._build.parameterized
        if stale_counts:
            raise ValueError(
                "Stale SwiftPM parameter_counts entries for missing or "
                + "non-parameterized Swift Testing IDs: "
                + ", ".join(sorted(stale_counts))
            )
        if not self._policy.reviewed_ids() <= discovered:
            raise ValueError("The reviewed SwiftPM parallel inventory is stale")
        if self._build.xctest.intersection(self._policy.known_issues or {}):
            raise ValueError("Known XCTest issues cannot be verified by this runner")
        return ids

    def _plan(self, ids: frozenset[str]) -> SwiftPartitionLanes:
        lanes = partition_swift_ids(ids, self._policy, self._build.xctest)
        # AI: Validate filter sizes before any body runs.
        for group in (lanes.exclusive, *lanes.workers):
            for _, included, available in self._products(group):
                _ = swift_native_selection(included, available)
        for binary, included, _ in self._products(lanes.exclusive, xctest=True):
            _ = xctest_arguments(binary, included)
        return lanes

    def _record_timings(
        self,
        output: Path,
        ids: frozenset[str],
        lanes: SwiftPartitionLanes,
        test_seconds: float,
    ) -> None:
        timings = {
            "build_seconds": self._build.build_seconds,
            "test_seconds": test_seconds,
            "isolated_cases": sum(map(len, lanes.workers)),
            "exclusive_cases": len(lanes.exclusive),
            "xctest_cases": len(ids & self._build.xctest),
        }
        _ = (output / "timing.json").write_text(json.dumps(timings) + "\n")

    def _remaining(self) -> int:
        remaining = int(self._deadline - time.monotonic())
        if remaining <= 0:
            raise TimeoutError("SwiftPM partition exceeded the test timeout")
        return remaining

    def _products(
        self, ids: frozenset[str], *, xctest: bool = False
    ) -> list[tuple[Path, frozenset[str], frozenset[str]]]:
        products: list[tuple[Path, frozenset[str], frozenset[str]]] = []
        all_cases = (
            self._build.xctest
            if xctest
            else self._build.discovered - self._build.xctest
        )
        for name, binary in self._build.binaries.items():
            available = frozenset(
                case for case in all_cases if case.startswith(name + ".")
            )
            if included := ids & available:
                products.append((binary, included, available))
        return products

    def _execute(
        self, output: Path, lanes: SwiftPartitionLanes
    ) -> list[_ProductResult]:
        prefix = "cortex-swift-" + uuid.uuid4().hex[:12]
        exclusive = (
            self._prepare_lane(output / "exclusive", lanes.exclusive, isolated=False)
            if lanes.exclusive
            else None
        )
        workers = [
            (self._prepare_lane(output / f"{prefix}-{index}", ids, isolated=True), ids)
            for index, ids in enumerate(lanes.workers, start=1)
        ]
        results = self._run_lane(exclusive, lanes.exclusive) if exclusive else []
        if workers:
            results.extend(self._run_parallel_workers(workers))
        return results

    def _prepare_lane(
        self, root: Path, ids: frozenset[str], *, isolated: bool
    ) -> SwiftNativeWorker:
        worker = SwiftNativeWorker.prepare(
            root, self._build.toolchain, isolated=isolated
        )
        missing = (ids & self._build.parameterized).difference(
            self._policy.parameter_counts
        )
        for binary, included, _ in self._products(missing):
            env = {**self._env, **worker.env(worker.root / binary.name)}
            skipped = self._policy.expected_skips(
                included, self._effective_environment(env)
            )
            if required := included - skipped:
                raise ValueError(
                    "Missing SwiftPM parameter_counts for runnable Swift Testing IDs: "
                    + ", ".join(sorted(required))
                )
        return worker

    def _run_parallel_workers(
        self, lanes: list[tuple[SwiftNativeWorker, frozenset[str]]]
    ) -> list[_ProductResult]:
        results: list[_ProductResult] = []
        errors: list[Exception] = []
        with ThreadPoolExecutor(max_workers=len(lanes)) as workers:
            futures = [
                workers.submit(self._run_lane, worker, ids) for worker, ids in lanes
            ]
            for future in futures:
                try:
                    results.extend(future.result())
                except (
                    OSError,
                    ValueError,
                    SwiftPartitionInterrupted,
                    subprocess.SubprocessError,
                ) as exc:
                    errors.append(exc)
            raise_swift_partition_error(errors)
        return results

    def _run_lane(
        self, worker: SwiftNativeWorker, ids: frozenset[str]
    ) -> list[_ProductResult]:
        xctest = self._products(ids, xctest=True)
        if xctest and worker.policy is not None:
            raise ValueError("XCTest cannot execute in a parallel worker")
        return [
            *(
                self._run_xctest(worker, binary, included)
                for binary, included, _ in xctest
            ),
            *(
                self._run_product(worker, binary, included, available)
                for binary, included, available in self._products(ids)
            ),
        ]

    def _run_xctest(
        self, worker: SwiftNativeWorker, binary: Path, included: frozenset[str]
    ) -> _ProductResult:
        output = worker.root / f"{binary.name}-xctest"
        output.mkdir()
        argv = xctest_arguments(binary, included)
        env = {**self._env, **worker.env(output)}
        result = run_logged_swift_native(
            self._root, output, argv, self._remaining(), env, self._launch
        )
        if result.returncode < 0:
            raise SwiftPartitionInterrupted(
                f"{binary.name} XCTest exited by signal ({output})"
            )
        transcript = result.stdout + "\n" + result.stderr
        if result.returncode:
            passed, failed = extract_swift_test_counts(transcript)
            raise SwiftPartitionTestFailure(f"XCTest failed ({output})", passed, failed)
        try:
            skipped = self._policy.expected_skips(
                included, self._effective_environment(env)
            )
            cases = verify_xctest_output(transcript, included, skipped)
        except ValueError as exc:
            raise SwiftPartitionEvidenceError(
                f"{binary.name}: {exc} ({output})"
            ) from exc
        return _ProductResult(cases, tuple(sorted(output.glob("*.profraw"))))

    def _run_product(
        self,
        worker: SwiftNativeWorker,
        binary: Path,
        included: frozenset[str],
        available: frozenset[str],
    ) -> _ProductResult:
        output = worker.root / binary.name
        output.mkdir()
        events = output / "events.jsonl"
        argv = self._build.toolchain.swift_test_arguments(
            worker, binary, included, available, events
        )
        env = {**self._env, **worker.env(output)}
        result = run_logged_swift_native(
            self._root, output, argv, self._remaining(), env, self._launch
        )
        outcome = interpret_swift_test_output(
            result.stdout, result.stderr, result.returncode
        )
        if result.returncode < 0:
            raise SwiftPartitionInterrupted(f"Swift signal at {output}")
        if result.returncode or outcome.status is not SwiftTestStatus.PASSED:
            passed, failed = swift_native_failure_counts(events, included)
            raise SwiftPartitionTestFailure(
                f"{binary.name}: {outcome.diagnostic} ({output})", passed, failed
            )
        cases = self._verified_swift_outcomes(
            events, included, env, outcome.known_issues
        )
        return _ProductResult(cases, tuple(sorted(output.glob("*.profraw"))))

    def _effective_environment(self, env: dict[str, str]) -> dict[str, str]:
        if self._protected is not None:
            return self._protected.environment(env)
        return {**os.environ, **env}

    def _verified_swift_outcomes(
        self,
        events: Path,
        included: frozenset[str],
        env: dict[str, str],
        reported_issues: int,
    ) -> SwiftNativeCases:
        try:
            expectations = SwiftNativeExpectations(
                parameter_counts=self._policy.parameter_counts,
                skipped=self._policy.expected_skips(
                    included, self._effective_environment(env)
                ),
            )
            cases = verify_swift_events(events, included, expectations)
        except (OSError, ValueError) as exc:
            raise SwiftPartitionEvidenceError(f"{events.parent}: {exc}") from exc
        if reported_issues != sum(cases.known_issues.values()):
            raise SwiftPartitionEvidenceError(f"{events}: known issue totals differ")
        if self._policy.known_issues is not None:
            expected_known = {
                case: count
                for case, count in self._policy.known_issues.items()
                if case in cases.passed
            }
            if cases.known_issues != expected_known:
                raise SwiftPartitionEvidenceError(
                    f"{events.parent}: Swift Testing known issues differ from policy"
                )
        return cases

    def _coverage(
        self,
        output: Path,
        results: list[_ProductResult],
        cases: tuple[SwiftNativeCases, ...],
        test_seconds: float,
        targets: tuple[str, ...] | None,
        sources: tuple[str, ...],
        excludes: list[re.Pattern[str]],
    ) -> SwiftPartitionResult:
        profile = output / "merged.profdata"
        objects, arguments = self._coverage_inputs(targets, profile)
        coverage: list[FileCoverageEntry] = []
        views: dict[str, str] | None = None
        try:
            self._merge_fresh_profiles(results, profile)
            if targets is None:
                coverage = self._full_coverage(output, arguments, excludes)
            else:
                views = self._selected_coverage_views(
                    output, arguments, objects, sources, excludes
                )
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            if targets is None:
                raise
            _ = (output / "coverage-error.log").write_text(str(exc))
        return SwiftPartitionResult(
            output, cases, coverage, views, self._build.build_seconds, test_seconds
        )

    def _full_coverage(
        self, output: Path, arguments: list[str], excludes: list[re.Pattern[str]]
    ) -> list[FileCoverageEntry]:
        return partition_swift_coverage(
            [*arguments, *swift_synapse_coverage_arguments(self._root)],
            output,
            excludes,
            self._remaining(),
        )

    def _selected_coverage_views(  # noqa: PLR0913
        self,
        output: Path,
        arguments: list[str],
        objects: list[Path],
        sources: tuple[str, ...],
        excludes: list[re.Pattern[str]],
    ) -> dict[str, str] | None:
        if not sources:
            return {}
        validate_swift_counters(
            arguments, output / "coverage.lcov", excludes, self._remaining()
        )
        return swift_coverage_views(
            self._root, output / "merged.profdata", objects, sources, self._remaining()
        )

    def _coverage_inputs(
        self, targets: tuple[str, ...] | None, profile: Path
    ) -> tuple[list[Path], list[str]]:
        objects = [
            path
            for name, path in self._build.binaries.items()
            if targets is None or name in targets
        ]
        arguments = [
            str(objects[0]),
            *(f"--object={obj}" for obj in objects[1:]),
            f"--instr-profile={profile}",
        ]
        return objects, arguments

    def _merge_fresh_profiles(
        self, results: list[_ProductResult], profile: Path
    ) -> None:
        if any(not result.profiles for result in results):
            raise ValueError("A Swift test process did not produce a fresh profile")
        profiles = [path for result in results for path in result.profiles]
        merge_swift_profiles(profiles, profile, self._remaining())
