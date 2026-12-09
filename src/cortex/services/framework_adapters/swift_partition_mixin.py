"""SwiftPM selected and partitioned test entry points for SwiftAdapter."""

import os
import platform
import re
import subprocess
import sys
from pathlib import Path

from cortex.config.swift_parallel_config import (
    SwiftProtectedRunConfig,
    load_swift_parallel_config,
)

from .base import CoverageGap, TestResult
from .swift_native_events import SwiftPartitionEvidenceError
from .swift_native_runner import SwiftPartitionInterrupted, SwiftPartitionTestFailure
from .swift_partition_build import prepare_swift_partition
from .swift_protected_run import SwiftProtectedRun
from .swift_test_files import SwiftTestFiles
from .swift_test_instrumented import (
    InstrumentedSwiftTests,
    fresh_swift_selection,
    selected_inventory_count,
    swift_target_filter,
)
from .swift_test_partition import (
    SwiftPartitionResult,
    SwiftTestPartition,
    partition_test_result,
)
from .swift_test_process import SwiftTestTimeout


class SwiftPartitionMixin:
    """Run SwiftPM partitions and selections through the adapter's Swift command."""

    def __init__(self, *args: object, **kwargs: object) -> None:
        """Keep initialization cooperative with the main Swift adapter."""
        super().__init__(*args, **kwargs)
        if not hasattr(self, "project_root"):
            self.project_root: Path = Path(".")
        self._swift_cov_extra_filename_re: list[re.Pattern[str]] = []

    def _run_swift(
        self,
        args: list[str],
        timeout: int | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:  # pragma: no cover
        raise NotImplementedError

    @staticmethod
    def _swift_test_env() -> dict[str, str]:  # pragma: no cover
        raise NotImplementedError

    def _resolve_swift_bin_path(
        self, timeout: int | None
    ) -> Path | None:  # pragma: no cover
        raise NotImplementedError

    def _run_tests_with_logging(
        self,
        timeout: int | None,
        coverage_threshold: float,
        test_filter: str | None = None,
        *,
        instrument_selection: bool = False,
    ) -> TestResult:  # pragma: no cover
        raise NotImplementedError

    def run_instrumented_selection(
        self, targets: tuple[str, ...], timeout: int, sources: tuple[str, ...]
    ) -> InstrumentedSwiftTests | None:
        """Verify the SwiftPM inventory, then produce fresh selected coverage."""
        try:
            expression = swift_target_filter(targets)
            partition = self._run_partition(timeout, targets, sources)
            if partition is not None:
                return InstrumentedSwiftTests(
                    tests=partition_test_result(partition, 0.0),
                    coverage_views=(
                        partition.views
                        if isinstance(partition, SwiftPartitionResult)
                        else None
                    ),
                )
            return self._stock_instrumented_selection(
                targets, timeout, sources, expression
            )
        except SwiftTestTimeout as exc:
            # AI: An unconfirmed cancellation cannot safely start a full fallback.
            if exc.verified:
                return None
            return InstrumentedSwiftTests(tests=self._timeout_test_result(exc.verified))
        except (OSError, ValueError, subprocess.SubprocessError):
            return None

    def run_test_file_selection(
        self, targets: tuple[str, ...], timeout: int, files: SwiftTestFiles
    ) -> InstrumentedSwiftTests | None:
        """Build tests and verify native outcomes without collecting coverage."""
        partition = self._run_partition(timeout, targets, files=files)
        if partition is None:
            return None
        return InstrumentedSwiftTests(
            tests=partition_test_result(partition, 0.0),
            selected_files=(
                partition.selected_files
                if isinstance(partition, SwiftPartitionResult)
                else ()
            ),
        )

    def _stock_instrumented_selection(
        self,
        targets: tuple[str, ...],
        timeout: int,
        sources: tuple[str, ...],
        expression: str,
    ) -> InstrumentedSwiftTests | None:
        bin_path = self._resolve_swift_bin_path(timeout)
        if bin_path is None:
            return None
        return fresh_swift_selection(
            self.project_root,
            bin_path,
            lambda: self._run_tests_with_logging(
                timeout, 0.0, expression, instrument_selection=True
            ),
            lambda: self._selected_swift_inventory(targets, timeout),
            targets,
            sources,
        )

    def _selected_swift_inventory(self, targets: tuple[str, ...], timeout: int) -> int:
        # AI: SwiftPM exports coverage only when the test command owns the build.
        # Discover from the just-built binaries without recompiling or writing profiles.
        inventory = self._run_swift(
            ["test", "--enable-code-coverage", "--skip-build", "list"],
            timeout=timeout,
            extra_env={**self._swift_test_env(), "LLVM_PROFILE_FILE": os.devnull},
        )
        if inventory.returncode:
            raise ValueError("Cannot verify the selected SwiftPM inventory")
        return selected_inventory_count(inventory.stdout, targets)

    def _prepare_partition(
        self, timeout: int
    ) -> SwiftTestPartition | TestResult | None:
        if sys.platform != "darwin" or platform.machine() != "arm64":
            return None
        try:
            policy = load_swift_parallel_config(self.project_root)
            if policy is None:
                return None
            env = self._swift_test_env()
            protected = self._protected_run(policy.protected_run)
            build = prepare_swift_partition(
                self.project_root,
                protected.swift if protected is not None else self._run_swift,
                timeout,
                env,
                atomic_coverage=policy.atomic_coverage,
                launch=protected.native if protected is not None else None,
            )
            return SwiftTestPartition(
                self.project_root, build, policy, env, timeout, protected
            )
        except SwiftTestTimeout as exc:
            return self._timeout_test_result(exc.verified)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            # AI: An opt-in failure must never start SwiftPM outside the requested protection.
            return self._error_test_result(
                f"Cannot prepare the SwiftPM partition: {exc}"
            )

    def _protected_run(
        self, config: SwiftProtectedRunConfig | None
    ) -> SwiftProtectedRun | None:
        return (
            SwiftProtectedRun.prepare(self.project_root, config)
            if config is not None
            else None
        )

    def _run_partition(
        self,
        timeout: int,
        targets: tuple[str, ...] | None = None,
        sources: tuple[str, ...] = (),
        *,
        files: SwiftTestFiles | None = None,
    ) -> SwiftPartitionResult | TestResult | None:
        run = self._prepare_partition(timeout)
        if not isinstance(run, SwiftTestPartition):
            return run
        try:
            return run.run(targets, sources, self._swift_cov_extra_filename_re, files)
        except SwiftTestTimeout as exc:
            return self._timeout_test_result(exc.verified)
        except SwiftPartitionEvidenceError as exc:
            return self._error_test_result(str(exc))
        except SwiftPartitionInterrupted as exc:
            return self._error_test_result(str(exc)).with_process_returncode(-1)
        except SwiftPartitionTestFailure as exc:
            return self._make_test_result(
                exc.passed, exc.failed, False, None, [], [], str(exc), [str(exc)], []
            )
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            return self._error_test_result(str(exc))

    @staticmethod
    def _make_test_result(  # noqa: PLR0913
        passed: int,
        failed: int,
        actual_ok: bool,
        coverage: float | None,
        gaps: list[CoverageGap],
        uncovered: list[CoverageGap],
        output: str,
        errors: list[str],
        warnings: list[str],
    ) -> TestResult:
        """Assemble the final ``TestResult`` from parsed counts and gate outcome."""
        total = passed + failed
        pass_rate = (passed / total) if total > 0 else 0.0
        return TestResult(
            success=actual_ok and len(errors) == 0,
            tests_run=total,
            tests_passed=passed,
            tests_failed=failed,
            pass_rate=pass_rate,
            coverage=coverage,
            coverage_gaps=gaps,
            uncovered_files=uncovered,
            output=output,
            errors=errors,
            warnings=warnings,
        )

    def _timeout_test_result(self, verified: bool = False) -> TestResult:
        """Build test result for timeout."""
        return TestResult(
            success=False,
            execution_uncertain=not verified,
            tests_run=0,
            tests_passed=0,
            tests_failed=0,
            pass_rate=0.0,
            coverage=None,
            output="Test execution timed out",
            errors=["Test execution exceeded timeout"],
        )

    def _error_test_result(self, message: str) -> TestResult:
        """Build test result for error."""
        return TestResult(
            success=False,
            tests_run=0,
            tests_passed=0,
            tests_failed=0,
            pass_rate=0.0,
            coverage=None,
            output=message,
            errors=[message],
        )
