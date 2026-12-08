"""Swift Framework Adapter

Adapter for Swift projects using Swift Package Manager (Package.swift) or
Xcode (.xcodeproj). Formatting respects project configuration and version pins. SPM uses
swift build/test; Xcode falls back to xcodebuild.
"""

import logging
import os
import platform
import re
import subprocess
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from cortex.config.swift_coverage_config import load_swift_coverage_config
from cortex.config.swift_parallel_config import (
    SwiftProtectedRunConfig,
    load_swift_parallel_config,
)
from cortex.config.swift_test_config import load_swift_test_config
from cortex.services.language_detector import LanguageDetector, LanguageInfo

from .base import (
    CheckResult,
    CoverageGap,
    FrameworkAdapter,
    ProgressCallback,
    TestResult,
)
from .python_adapter_parsing import coverage_accept_and_warning
from .swift_coverage import (
    FileCoverageEntry,
    build_coverage_gaps,
    build_swift_llvm_cov_ignore_regex,
    build_uncovered_files,
    compile_swift_coverage_exclude_regexes,
    default_profdata_path,
    find_package_tests_executable,
    llvm_cov_export_per_file,
    merge_profraw_to_profdata,
    parse_llvm_cov_report_line_coverage_fraction,
    pick_codecov_json_file,
    read_swift_codecov_json_per_file,
)
from .swift_formatting import run_swift_format
from .swift_native_events import SwiftPartitionEvidenceError
from .swift_native_runner import (
    SwiftPartitionInterrupted,
    SwiftPartitionTestFailure,
)
from .swift_partition_build import prepare_swift_partition
from .swift_protected_run import SwiftProtectedRun
from .swift_test_diagnostics import (
    SwiftTestOutcome,
    SwiftTestStatus,
    build_swift_test_errors,
    extract_swift_test_counts,
    interpret_swift_test_output,
    stderr_tail,
)
from .swift_test_instrumented import (
    InstrumentedSwiftTests,
    fresh_swift_selection,
    selected_inventory_count,
    swift_target_filter,
)
from .swift_test_logging import SwiftTestLogRecord, write_swift_test_log
from .swift_test_partition import (
    SwiftPartitionResult,
    SwiftTestPartition,
    partition_test_result,
)
from .swift_test_process import SwiftTestTimeout, run_timed_swift_test
from .swift_xcodebuild_mixin import SwiftXcodebuildMixin
from .test_selection import (
    selected_swift_result,
    swift_test_arguments,
    validate_swift_test_filter,
)

logger = logging.getLogger(__name__)

_SWIFT_ERROR_LINE_RE = re.compile(r"error:\s+.*|\.swift:\d+:\d+:\s+error:", re.I)

_SwiftOutcomeDetails = tuple[
    bool, float | None, list[str], list[CoverageGap], list[str], list[CoverageGap]
]


def _decode_timeout_output(output: str | bytes | None) -> str:
    return (
        output.decode("utf-8", errors="replace")
        if isinstance(output, bytes)
        else (output or "")
    )


class SwiftAdapter(SwiftXcodebuildMixin, FrameworkAdapter):
    """Adapter for Swift projects (Swift Package Manager)."""

    @classmethod
    def detect(cls, path: Path) -> LanguageInfo | None:
        """Detect if path is a Swift project. Reuses LanguageDetector."""
        info = LanguageDetector(str(path)).detect_language()
        if info is not None and info.language == "swift":
            return info
        return None

    # Preferred simulator names in priority order — first available wins.
    _PREFERRED_SIMULATORS = [
        "iPhone 16 Pro",
        "iPhone 16",
        "iPhone 17 Pro",
        "iPhone 17",
        "iPhone 15 Pro",
        "iPhone 15",
        "iPhone 14 Pro",
        "iPhone 14",
        "iPhone 13",
        "iPhone 12",
        "iPhone 11",
    ]

    def __init__(self, project_root: str | None = None) -> None:
        """Initialize Swift adapter.

        Args:
            project_root: Path to project root directory.
        """
        super().__init__(project_root)
        self._swift_coverage_cfg = load_swift_coverage_config(self.project_root)
        self._swift_cov_extra_filename_re = compile_swift_coverage_exclude_regexes(
            list(self._swift_coverage_cfg.exclude_filename_regex_patterns)
        )
        self._xcodebuild_skip_testing = load_swift_test_config(
            self.project_root
        ).skip_testing
        self._cached_bin_path: Path | None = None
        self._cached_simulator_destination: str | None = None

    def has_package_swift(self) -> bool:
        """Return True if Package.swift exists in project root."""
        return (self.project_root / "Package.swift").is_file()

    def has_xcodeproj(self) -> bool:
        """Return True if an .xcodeproj exists in project root."""
        return any(self.project_root.glob("*.xcodeproj"))

    def _run_swift(
        self,
        args: list[str],
        timeout: int | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        """Run swift command in project root.

        Captures raw bytes and decodes with ``errors="replace"`` so that binary
        content in test output (e.g. PNG snapshot bytes starting with 0x89) does
        not raise ``UnicodeDecodeError`` and crash the quality gate.

        ``extra_env`` is merged over ``os.environ`` for the child process. Used
        by ``run_tests`` to disable MLX Metal by default (SIGBUS workaround on
        Apple Silicon when ``swift test`` output is captured).
        """
        cmd = ["swift", *args]
        env: dict[str, str] | None = None
        if extra_env:
            env = {**os.environ, **extra_env}
        if args[:1] == ["test"] and timeout is not None:
            raw = run_timed_swift_test(cmd, self.project_root, timeout, env)
        else:
            raw = subprocess.run(
                cmd,
                cwd=self.project_root,
                capture_output=True,
                timeout=timeout,
                env=env,
            )
        stdout = raw.stdout.decode("utf-8", errors="replace") if raw.stdout else ""
        stderr = raw.stderr.decode("utf-8", errors="replace") if raw.stderr else ""
        return subprocess.CompletedProcess(
            args=raw.args,
            returncode=raw.returncode,
            stdout=stdout,
            stderr=stderr,
        )

    @staticmethod
    def _swift_test_env() -> dict[str, str]:
        """Return env overrides for ``swift test`` subprocess.

        Disables MLX Metal by default (``MLX_DISABLE_METAL=1``) to avoid
        intermittent SIGBUS when ``swift test`` output is captured on Apple
        Silicon. Set ``SWIFT_TEST_ALLOW_METAL=1`` in the parent env to opt out.
        """
        if os.getenv("SWIFT_TEST_ALLOW_METAL", "").lower() in {"1", "true", "yes"}:
            return {}
        return {"MLX_DISABLE_METAL": "1"}

    def run_tests(
        self,
        timeout: int | None = None,
        coverage_threshold: float = 0.90,
        max_failures: int | None = None,
        progress_callback: ProgressCallback | None = None,
        include_slow_tests: bool = False,
        test_filter: str | None = None,
    ) -> TestResult:
        """Run test suite via swift test (SPM) or xcodebuild test (Xcode).

        Uses :func:`interpret_swift_test_output` to reconcile the process
        exit with each runner's terminal evidence and the narrow SwiftPM
        SIGBUS teardown exception. A full :file:`.cortex/.session/logs/swift-test-<ts>.log`
        transcript is written for every invocation so users can share the
        exact failure shape with the maintainers.
        """
        if test_filter is not None:
            validate_swift_test_filter(test_filter, self.has_package_swift())
            return self._run_tests_with_logging(
                timeout, coverage_threshold, test_filter
            )
        if not self.has_package_swift():
            return self._run_xcodebuild_tests(timeout)
        partition = self._run_partition(timeout or 900)
        if partition is not None:
            return partition_test_result(partition, coverage_threshold)
        return self._run_tests_with_logging(timeout, coverage_threshold)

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
    ) -> SwiftPartitionResult | TestResult | None:
        run = self._prepare_partition(timeout)
        if not isinstance(run, SwiftTestPartition):
            return run
        try:
            return run.run(targets, sources, self._swift_cov_extra_filename_re)
        except SwiftTestTimeout as exc:
            return self._timeout_test_result(exc.verified)
        except SwiftPartitionEvidenceError as exc:
            if targets is not None:
                raise
            return self._error_test_result(str(exc))
        except SwiftPartitionInterrupted as exc:
            return self._error_test_result(str(exc)).with_process_returncode(-1)
        except SwiftPartitionTestFailure as exc:
            return self._make_test_result(
                exc.passed, exc.failed, False, None, [], [], str(exc), [str(exc)], []
            )
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            return self._error_test_result(str(exc))

    def _run_tests_with_logging(
        self,
        timeout: int | None,
        coverage_threshold: float,
        test_filter: str | None = None,
        *,
        instrument_selection: bool = False,
    ) -> TestResult:
        """Execute ``swift test`` and classify its outcome from the output."""
        extra_env = self._swift_test_env()
        # Serialize test cases, not the concurrent tasks created within each test.
        args = swift_test_arguments(test_filter)
        if instrument_selection:
            args.insert(1, "--enable-code-coverage")
        argv = ["swift", *args]
        start = time.monotonic()
        try:
            result = self._run_swift(args, timeout=timeout, extra_env=extra_env)
        except subprocess.TimeoutExpired as exc:
            return self._handle_swift_test_timeout(exc, argv, extra_env, start)
        except Exception as e:
            return self._error_test_result(str(e))
        return self._classify_and_finalize(
            result,
            argv,
            extra_env,
            start,
            timeout,
            coverage_threshold,
            test_filter,
        )

    def _classify_and_finalize(  # noqa: PLR0913
        self,
        result: subprocess.CompletedProcess[str],
        argv: list[str],
        extra_env: dict[str, str] | None,
        start: float,
        timeout: int | None,
        coverage_threshold: float,
        test_filter: str | None = None,
    ) -> TestResult:
        """Interpret ``swift test`` output, write the log, and finalize the gate result."""
        outcome = interpret_swift_test_output(
            result.stdout, result.stderr, result.returncode
        )
        self._log_swift_test_run(
            argv=argv,
            extra_env=extra_env,
            returncode=result.returncode,
            stdout=result.stdout,
            stderr=result.stderr,
            elapsed=time.monotonic() - start,
            outcome=outcome,
        )
        if test_filter is not None:
            output = result.stdout + result.stderr
            return selected_swift_result(
                output, outcome, self.extract_test_counts(output)
            ).with_process_returncode(result.returncode)
        return self._build_completed_process_test_result(
            result, outcome, timeout, coverage_threshold
        ).with_process_returncode(result.returncode)

    def _build_completed_process_test_result(
        self,
        result: subprocess.CompletedProcess[str],
        outcome: SwiftTestOutcome,
        timeout: int | None,
        coverage_threshold: float,
    ) -> TestResult:
        """Build final gate TestResult from subprocess output + interpreted outcome."""
        output = result.stdout + result.stderr
        passed, failed = self.extract_test_counts(output)
        details = self._build_swift_test_outcome_details(
            outcome.status == SwiftTestStatus.PASSED,
            timeout,
            coverage_threshold,
            failed,
            output,
            result.returncode,
            stderr_tail(result.stderr),
            outcome,
        )
        actual_ok, coverage, errors, gaps, effective_warnings, uncovered = details
        return self._make_test_result(
            passed,
            failed,
            actual_ok,
            coverage,
            gaps,
            uncovered,
            output,
            errors,
            effective_warnings,
        )

    def _handle_swift_test_timeout(
        self,
        exc: subprocess.TimeoutExpired,
        argv: list[str],
        extra_env: dict[str, str] | None,
        start: float,
    ) -> TestResult:
        """Log a timed-out ``swift test`` before returning the timeout result."""
        verified = isinstance(exc, SwiftTestTimeout) and exc.verified
        outcome = SwiftTestOutcome(
            status=SwiftTestStatus.HARNESS_FAILURE,
            diagnostic=f"swift test exceeded timeout. Descendant completion verified: {verified}.",
        )
        self._log_swift_test_run(
            argv=argv,
            extra_env=extra_env,
            returncode=-1,
            stdout=_decode_timeout_output(exc.stdout),
            stderr=_decode_timeout_output(exc.stderr),
            elapsed=time.monotonic() - start,
            outcome=outcome,
            resolve_bin_path=False,
        )
        return self._timeout_test_result(verified)

    def _log_swift_test_run(  # noqa: PLR0913
        self,
        argv: list[str],
        extra_env: dict[str, str] | None,
        returncode: int,
        stdout: str,
        stderr: str,
        elapsed: float,
        outcome: SwiftTestOutcome,
        resolve_bin_path: bool = True,
    ) -> None:
        """Persist a comprehensive swift test transcript for user attachments.

        Best-effort: any subprocess failure during codecov-dir resolution is
        swallowed so logging never breaks the gate.
        """
        _ = write_swift_test_log(
            project_root=self.project_root,
            record=SwiftTestLogRecord(
                argv=argv,
                cwd=self.project_root,
                extra_env=extra_env,
                returncode=returncode,
                stdout=stdout,
                stderr=stderr,
                outcome=outcome,
                elapsed_seconds=elapsed,
                codecov_dir=self._log_codecov_dir() if resolve_bin_path else None,
            ),
        )

    def _log_codecov_dir(self) -> Path | None:
        try:
            bin_path = self._resolve_swift_bin_path(None)
        except Exception:
            return None
        return bin_path / "codecov" if bin_path is not None else None

    def _llvm_cov_report_argv(self, binary: Path, profdata: Path) -> list[str]:
        """Build argv for ``llvm-cov report`` (macOS uses ``xcrun``)."""
        ignore = build_swift_llvm_cov_ignore_regex(
            list(self._swift_coverage_cfg.exclude_filename_regex_patterns)
        )
        tail = [
            "report",
            str(binary),
            f"-instr-profile={profdata}",
            f"-ignore-filename-regex={ignore}",
        ]
        if sys.platform == "darwin":
            return ["xcrun", "llvm-cov", *tail]
        return ["llvm-cov", *tail]

    @staticmethod
    def _coverage_json_absent_teardown(outcome: SwiftTestOutcome | None) -> bool:
        """Return True when coverage data is unreliable due to a post-run crash.

        When ``swift test`` exits via a teardown signal (e.g. SIGSEGV on Apple
        Silicon), the Swift Testing ``*.profraw`` file is never flushed to disk.
        Merging only the XCTest profraw produces a misleadingly low fraction
        (~50 % instead of 90 %+), so the caller should skip coverage rather
        than report an inaccurate value.
        """
        if outcome is None or outcome.teardown_signal is None:
            return False
        logger.info(
            "swift_adapter: coverage JSON absent and test harness exited via signal %s — skipping coverage (incomplete profraw data)",  # noqa: E501
            outcome.teardown_signal,
        )
        return True

    def _collect_line_coverage_fraction(
        self, timeout: int | None, outcome: SwiftTestOutcome | None = None
    ) -> tuple[float | None, bool, list[FileCoverageEntry]]:
        """Return ``(fraction, collected, per_file)`` after ``swift test``."""
        bin_path = self._resolve_swift_bin_path(timeout)
        if bin_path is None:
            return None, False, []
        _ = merge_profraw_to_profdata(bin_path, timeout)
        profdata = default_profdata_path(bin_path)
        if not profdata.is_file():
            return None, False, []
        frac, per_file = self._coverage_from_json(profdata.parent)
        if frac is not None:
            return frac, True, per_file
        if self._coverage_json_absent_teardown(outcome):
            return None, False, []
        exe = find_package_tests_executable(bin_path)
        if exe is not None:
            export_per_file = llvm_cov_export_per_file(
                exe, profdata, self._swift_cov_extra_filename_re, timeout
            )
            if export_per_file:
                total = sum(e.lines_total for e in export_per_file)
                if total > 0:
                    covered = sum(e.lines_covered for e in export_per_file)
                    return covered / total, True, export_per_file
        frac = self._coverage_from_llvm_cov(bin_path, profdata, timeout)
        if frac is None:
            return None, False, []
        return frac, True, []

    def _resolve_swift_bin_path(self, timeout: int | None) -> Path | None:
        """Resolve SwiftPM bin path via ``swift build --show-bin-path``.

        Result is cached for the adapter's lifetime — the bin path never
        changes within a session and re-running ``swift build`` on every gate
        call can fail under concurrent lock contention.
        """
        if self._cached_bin_path is not None and self._cached_bin_path.is_dir():
            return self._cached_bin_path
        bin_path_res = self._run_swift(["build", "--show-bin-path"], timeout=timeout)
        if bin_path_res.returncode != 0:
            return None
        bin_text = (bin_path_res.stdout + bin_path_res.stderr).strip()
        if not bin_text:
            return None
        resolved = Path(bin_text.splitlines()[-1].strip())
        self._cached_bin_path = resolved
        return resolved

    def _coverage_from_json(
        self, codecov_dir: Path
    ) -> tuple[float | None, list[FileCoverageEntry]]:
        """Read coverage fraction and per-file entries from JSON export."""
        json_path = pick_codecov_json_file(codecov_dir)
        if json_path is None:
            return None, []
        per_file = read_swift_codecov_json_per_file(
            json_path, self._swift_cov_extra_filename_re
        )
        if not per_file:
            return None, []
        total = sum(e.lines_total for e in per_file)
        if total <= 0:
            return None, per_file
        covered = sum(e.lines_covered for e in per_file)
        return covered / total, per_file

    def _coverage_from_llvm_cov(
        self,
        bin_path: Path,
        profdata: Path,
        timeout: int | None,
    ) -> float | None:
        """Read coverage fraction via ``llvm-cov report`` fallback path."""
        exe = find_package_tests_executable(bin_path)
        if exe is None:
            return None
        argv = self._llvm_cov_report_argv(exe, profdata)
        raw = subprocess.run(
            argv,
            cwd=self.project_root,
            capture_output=True,
            text=False,
            timeout=timeout,
        )
        report = ""
        if raw.stdout:
            report += raw.stdout.decode("utf-8", errors="replace")
        if raw.stderr:
            report += raw.stderr.decode("utf-8", errors="replace")
        if raw.returncode != 0:
            return None
        return parse_llvm_cov_report_line_coverage_fraction(report)

    def _build_swift_test_outcome_details(  # noqa: PLR0913
        self,
        tests_ok: bool,
        timeout: int | None,
        coverage_threshold: float,
        failed: int,
        output: str,
        returncode: int,
        stderr_tail_text: str,
        outcome: SwiftTestOutcome | None,
    ) -> _SwiftOutcomeDetails:
        """Compute verdict, errors, gaps, warnings, and uncovered files for swift test output."""
        actual_ok, coverage, warnings, per_file = self._coverage_gate_outcome(
            tests_ok, timeout, coverage_threshold, outcome
        )
        errors = build_swift_test_errors(
            actual_ok,
            coverage,
            coverage_threshold,
            tests_ok,
            failed,
            output,
            returncode,
            stderr_tail_text,
            outcome,
        )
        gaps = self._build_coverage_gaps(per_file, coverage, coverage_threshold)
        uncovered = build_uncovered_files(per_file)
        effective_warnings = self._append_teardown_warning(
            warnings, outcome, tests_ok, returncode
        )
        return actual_ok, coverage, errors, gaps, effective_warnings, uncovered

    @staticmethod
    def _append_teardown_warning(
        warnings: list[str],
        outcome: SwiftTestOutcome | None,
        tests_ok: bool,
        returncode: int,
    ) -> list[str]:
        """Append a post-run-signal caveat when swift test passed under teardown crash."""
        effective = list(warnings)
        if outcome is not None and outcome.teardown_signal is not None and tests_ok:
            effective.append(
                f"swift test exited {returncode} after all tests passed "
                + f"(post-run signal {outcome.teardown_signal}); treated as success"
            )
        return effective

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

    @staticmethod
    def _build_coverage_gaps(
        per_file: list[FileCoverageEntry],
        coverage: float | None,
        threshold: float,
    ) -> list[CoverageGap]:
        """Build top coverage gaps when below threshold."""
        return build_coverage_gaps(per_file, coverage, threshold)

    def _coverage_gate_outcome(
        self,
        tests_ok: bool,
        timeout: int | None,
        coverage_threshold: float,
        outcome: SwiftTestOutcome | None = None,
    ) -> tuple[bool, float | None, list[str], list[FileCoverageEntry]]:
        """Evaluate test+coverage gate; return (ok, coverage, warnings, per_file)."""
        if not tests_ok:
            return False, None, [], []
        frac, collected, per_file = self._collect_line_coverage_fraction(
            timeout, outcome
        )
        if not collected or frac is None:
            return True, None, [], []
        cov_ok, cov_warn = coverage_accept_and_warning(frac, coverage_threshold)
        return cov_ok, frac, cov_warn, per_file

    def extract_test_counts(self, output: str) -> tuple[int, int]:
        """Count passed and failed tests from swift test summary output."""
        return extract_swift_test_counts(output)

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

    def fix_errors(
        self,
        error_types: Sequence[str] | None = None,
        auto_fix: bool = True,
        strict_mode: bool = False,
    ) -> CheckResult:
        """Fix errors using the project-selected Swift formatter."""
        if not error_types or "formatting" in error_types:
            fmt_r = self.format_code()
            return CheckResult(
                check_type="fix_errors",
                success=fmt_r.success,
                output=fmt_r.output,
                errors=fmt_r.errors,
                warnings=fmt_r.warnings,
                files_modified=fmt_r.files_modified,
            )
        return CheckResult(
            check_type="fix_errors",
            success=True,
            output="",
            errors=[],
            warnings=[],
            files_modified=[],
        )

    def format_code(self) -> CheckResult:
        """Apply the project-selected formatter to explicit owned Swift sources."""
        return run_swift_format(self.project_root, check=False)

    def type_check(self) -> CheckResult:
        """Run type checker via swift build (SPM) or xcodebuild build (Xcode)."""
        if not self.has_package_swift():
            return self._type_check_xcodebuild()
        try:
            result = self._run_swift(["build"])
            output = result.stdout + result.stderr
            errs = self._parse_build_errors(output) if result.returncode != 0 else []
            return CheckResult(
                check_type="type_check",
                success=result.returncode == 0,
                output=output,
                errors=errs,
                warnings=[],
                files_modified=[],
            )
        except Exception as e:
            return CheckResult(
                check_type="type_check",
                success=False,
                output=str(e),
                errors=[str(e)],
                warnings=[],
                files_modified=[],
            )

    def _parse_build_errors(self, output: str) -> list[str]:
        """Extract error lines from swift build output."""
        errors: list[str] = []
        for line in output.splitlines():
            s = line.strip()
            if s and _SWIFT_ERROR_LINE_RE.search(s):
                errors.append(s)
        return errors

    def lint_code(self) -> CheckResult:
        """Run linter via swift build (build catches many issues)."""
        return self.type_check()
