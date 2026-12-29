"""Python Framework Adapter

Adapter for Python projects using pytest, ruff, pyright, and black.
"""

import os
import subprocess
from collections.abc import Sequence
from pathlib import Path

from cortex.core.path_resolver import get_venv_bin_path
from cortex.services.language_detector import LanguageDetector, LanguageInfo

from .base import (
    CheckResult,
    FrameworkAdapter,
    ProgressCallback,
    TestResult,
)
from .python_adapter_checks import (
    get_type_check_script_path,
    run_black_formatting,
    run_ruff_fix,
    run_ruff_import_sorting,
    type_check_pyright_only,
    type_check_via_script,
)
from .python_adapter_parsing import (
    parse_lint_errors,
    parse_pytest_output,
    parse_tests_collected,
    parse_type_errors,
)
from .python_test_cleanup import PytestTimeout
from .python_test_process import PytestDeadline, run_pytest
from .test_selection import (
    selected_pytest_command,
    selected_pytest_result,
    validate_test_filter,
)

_DEFAULT_STREAMING_TIMEOUT = 3600


class PythonAdapter(FrameworkAdapter):
    """Adapter for Python projects."""

    @classmethod
    def detect(cls, path: Path) -> LanguageInfo | None:
        """Detect if path is a Python project. Reuses LanguageDetector."""
        info = LanguageDetector(str(path)).detect_language()
        if info is not None and info.language == "python":
            return info
        return None

    def __init__(self, project_root: str | None = None) -> None:
        """Initialize Python adapter."""
        super().__init__(project_root)
        self.venv_bin = get_venv_bin_path(self.project_root)
        self._xdist_available: bool = False

    def get_command(self, tool: str) -> str:
        """Get full path to tool command. Never relies on PATH (MCP-safe)."""
        venv_tool = self.venv_bin / tool
        if venv_tool.exists():
            return str(venv_tool)
        cwd_venv = get_venv_bin_path(Path.cwd()) / tool
        if cwd_venv.exists():
            return str(cwd_venv)
        msg = (
            f"{tool} not found at {venv_tool} or at {cwd_venv}. "
            + "Ensure .venv is set up (e.g. uv sync) and run from project root."
        )
        raise FileNotFoundError(msg)

    def run_tests(
        self,
        timeout: int | None = None,
        coverage_threshold: float = 0.90,
        max_failures: int | None = None,
        progress_callback: ProgressCallback | None = None,
        include_slow_tests: bool = False,
        test_filter: str | None = None,
    ) -> TestResult:
        """Use a single budget even when test discovery precedes the run."""
        if test_filter is not None:
            validate_test_filter(test_filter)
        if timeout is None and progress_callback is not None and test_filter is None:
            timeout = _DEFAULT_STREAMING_TIMEOUT
        deadline = PytestDeadline(timeout)
        try:
            cmd = self._build_test_command(
                coverage_threshold,
                max_failures,
                include_slow_tests,
                test_filter,
                deadline,
            )
            completed = self._execute_pytest_command(
                cmd, deadline, include_slow_tests, test_filter, progress_callback
            )
        except subprocess.TimeoutExpired as exc:
            return self._create_timeout_result(exc)
        except Exception as exc:
            return self._pytest_error_result(exc, progress_callback is not None)
        return self._pytest_result(completed, coverage_threshold, test_filter)

    def _execute_pytest_command(
        self,
        cmd: list[str],
        deadline: PytestDeadline,
        include_slow_tests: bool,
        test_filter: str | None,
        progress_callback: ProgressCallback | None,
    ) -> subprocess.CompletedProcess[str]:
        total = 0
        if progress_callback is not None:
            total = (
                self._collect_test_count(include_slow_tests, test_filter, deadline) or 0
            )
        return run_pytest(cmd, self.project_root, deadline, progress_callback, total)

    def _pytest_result(
        self,
        completed: subprocess.CompletedProcess[str],
        coverage_threshold: float,
        test_filter: str | None,
    ) -> TestResult:
        output = completed.stdout + completed.stderr
        code = completed.returncode
        result = (
            selected_pytest_result(output, code)
            if test_filter is not None
            else parse_pytest_output(
                output, code == 0, coverage_threshold, self.project_root
            )
        )
        return result.with_process_returncode(code)

    def _pytest_parallel_requested(self) -> bool:
        """Return True if parallel test runs are allowed."""
        val = os.environ.get("CORTEX_PYTEST_PARALLEL", "").strip().lower()
        if val in ("0", "false", "no"):
            return False
        return True

    def _pytest_probe(
        self, command: list[str], deadline: PytestDeadline
    ) -> subprocess.CompletedProcess[str]:
        result = run_pytest(command, self.project_root, deadline)
        if result.returncode < 0:
            raise subprocess.SubprocessError("Pytest discovery was interrupted")
        return result

    def _has_pytest_xdist(self, deadline: PytestDeadline) -> bool:
        """Return True if pytest-xdist is installed."""
        try:
            python_exe = self.get_command("python")
            result = self._pytest_probe(
                [
                    python_exe,
                    "-m",
                    "pytest",
                    "tests/",
                    "-n",
                    "auto",
                    "--collect-only",
                    "-q",
                ],
                deadline.limited(30),
            )
            out = (result.stdout or "") + (result.stderr or "")
            self._xdist_available = (
                result.returncode == 0 and "unrecognized arguments" not in out
            )
        except FileNotFoundError:
            self._xdist_available = False
        return self._xdist_available

    def _build_test_command(
        self,
        coverage_threshold: float,
        max_failures: int | None,
        include_slow_tests: bool = False,
        test_filter: str | None = None,
        deadline: PytestDeadline | None = None,
    ) -> list[str]:
        """Build pytest command with options."""
        python_exe = self.get_command("python")
        cmd = [
            python_exe,
            "-m",
            "pytest",
            "tests/",
            "-v",
            "--cov=src/cortex",
            "--cov-report=xml",
            "--cov-report=term",
            f"--cov-fail-under={int(coverage_threshold * 100)}",
        ]
        if test_filter is not None:
            cmd = selected_pytest_command(cmd, test_filter)
        self._add_parallel_option(cmd, test_filter, deadline or PytestDeadline(None))
        if not include_slow_tests:
            cmd.extend(["-m", "not slow"])
        if max_failures:
            cmd.extend(["--maxfail", str(max_failures)])
        return cmd

    def _add_parallel_option(
        self, command: list[str], test_filter: str | None, deadline: PytestDeadline
    ) -> None:
        """Keep explicit selections local while preserving full-suite parallelism."""
        if (
            test_filter is None
            and self._pytest_parallel_requested()
            and self._has_pytest_xdist(deadline)
        ):
            command.extend(["-n", "auto"])

    def _collect_test_count(
        self,
        include_slow_tests: bool = False,
        test_filter: str | None = None,
        deadline: PytestDeadline | None = None,
    ) -> int | None:
        """Run pytest --collect-only -q and return total test count."""
        python_exe = self.get_command("python")
        collect_cmd = [
            python_exe,
            "-m",
            "pytest",
            "tests/",
            "--collect-only",
            "-q",
        ]
        if test_filter is not None:
            validate_test_filter(test_filter)
            collect_cmd.extend(["-k", test_filter])
        if not include_slow_tests:
            collect_cmd.extend(["-m", "not slow"])
        budget = (deadline or PytestDeadline(None)).limited(60)
        result = self._pytest_probe(collect_cmd, budget)
        return parse_tests_collected(result.stdout + result.stderr)

    def _create_timeout_result(self, exc: subprocess.TimeoutExpired) -> TestResult:
        """Retain the final diagnostic fragment even without a complete line."""
        detail = exc.output.decode(errors="replace") if exc.output else ""
        return TestResult(
            success=False,
            execution_uncertain=not isinstance(exc, PytestTimeout) or not exc.verified,
            tests_run=0,
            tests_passed=0,
            tests_failed=0,
            pass_rate=0.0,
            coverage=None,
            output=f"Test execution timed out\n{detail}".rstrip(),
            errors=["Test execution exceeded timeout"],
        )

    def _pytest_error_result(self, exc: Exception, streaming: bool) -> TestResult:
        """Only an interrupted launch needs descendant completion review."""
        error = str(exc)
        if not isinstance(exc, (OSError, subprocess.SubprocessError)):
            mode = "streaming " if streaming else ""
            error = f"Unexpected error during {mode}test execution: {exc}"
        return TestResult(
            success=False,
            execution_uncertain=isinstance(exc, subprocess.SubprocessError),
            tests_run=0,
            tests_passed=0,
            tests_failed=0,
            pass_rate=0.0,
            coverage=None,
            output=error,
            errors=[error],
        )

    def fix_errors(
        self,
        error_types: Sequence[str] | None = None,
        auto_fix: bool = True,
        strict_mode: bool = False,
    ) -> CheckResult:
        """Fix errors using ruff and formatting tools."""
        files_modified: list[str] = []
        errors: list[str] = []
        warnings: list[str] = []
        output_parts: list[str] = []

        self._fix_linting_errors(
            error_types, files_modified, errors, warnings, output_parts
        )
        self._fix_formatting_errors(error_types, files_modified, errors, output_parts)

        return CheckResult(
            check_type="fix_errors",
            success=len(errors) == 0,
            output="\n".join(output_parts),
            errors=errors,
            warnings=warnings,
            files_modified=list(set(files_modified)),
        )

    def _fix_linting_errors(
        self,
        error_types: Sequence[str] | None,
        files_modified: list[str],
        errors: list[str],
        warnings: list[str],
        output_parts: list[str],
    ) -> None:
        """Fix linting errors."""
        if not error_types or "linting" in error_types:
            lint_result = self._run_ruff_fix()
            output_parts.append(lint_result.output)
            files_modified.extend(lint_result.files_modified)
            errors.extend(lint_result.errors)
            warnings.extend(lint_result.warnings)

    def _fix_formatting_errors(
        self,
        error_types: Sequence[str] | None,
        files_modified: list[str],
        errors: list[str],
        output_parts: list[str],
    ) -> None:
        """Fix formatting errors."""
        if not error_types or "formatting" in error_types:
            format_result = self.format_code()
            output_parts.append(format_result.output)
            files_modified.extend(format_result.files_modified)
            errors.extend(format_result.errors)

    def format_code(self) -> CheckResult:
        """Format code using black and ruff import sorting."""
        files_modified: list[str] = []
        errors: list[str] = []
        output_parts: list[str] = []

        run_black_formatting(self.project_root, self.get_command, errors, output_parts)
        run_ruff_import_sorting(
            self.project_root, self.get_command, errors, output_parts
        )

        return CheckResult(
            check_type="format",
            success=len(errors) == 0,
            output="\n".join(output_parts),
            errors=errors,
            warnings=[],
            files_modified=files_modified,
        )

    def type_check(self) -> CheckResult:
        """Run type checker matching CI scope."""
        script_path = get_type_check_script_path(self.project_root)
        if script_path.exists():
            return type_check_via_script(
                self.project_root,
                self.venv_bin,
                script_path,
                parse_type_errors,
            )
        return type_check_pyright_only(
            self.project_root, self.get_command, parse_type_errors
        )

    def lint_code(self) -> CheckResult:
        """Run ruff linter."""
        return self._run_ruff_fix()

    def _run_ruff_fix(self) -> CheckResult:
        """Run ruff with auto-fix, then verify no errors remain."""
        return run_ruff_fix(self.project_root, self.get_command, parse_lint_errors)
