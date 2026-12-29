"""Tests for Python framework adapter."""

# cspell:words waitpid WNOHANG

import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import chdir
from pathlib import Path
from typing import cast
from unittest.mock import MagicMock, patch

import pytest

from cortex.core.path_resolver import get_venv_bin_path
from cortex.services.framework_adapters import python_adapter, python_test_process
from cortex.services.framework_adapters.python_adapter import PythonAdapter
from cortex.services.framework_adapters.python_test_cleanup import (
    PytestTimeout,
    cancel_pytest,
)
from cortex.services.framework_adapters.python_test_process import PytestDeadline


class TestPythonAdapter:
    """Test Python framework adapter."""

    def test_init_with_project_root(self) -> None:
        """Test adapter initialization with project root."""
        with tempfile.TemporaryDirectory() as tmpdir:
            adapter = PythonAdapter(str(tmpdir))
            assert adapter.project_root == Path(tmpdir)

    def test_init_without_project_root(self) -> None:
        """Test adapter initialization without project root."""
        adapter = PythonAdapter()
        assert adapter.project_root == Path.cwd()

    @patch.object(python_adapter, "run_pytest")
    def test_run_tests_success(self, mock_run: MagicMock) -> None:
        """Test successful test execution."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            venv_bin = get_venv_bin_path(project_root)
            venv_bin.mkdir(parents=True)
            (venv_bin / "pytest").touch()

            mock_result = MagicMock()
            mock_result.returncode = 0
            # Parser finds the summary line by " in " (timing) + passed/failed + digits;
            # the time value is not parsed, so any " in ..." (e.g. " in 1.23s") is enough.
            mock_result.stdout = "10 passed, 0 failed in 1.23s\nTOTAL 95%"
            mock_result.stderr = ""
            mock_run.return_value = mock_result

            adapter = PythonAdapter(str(project_root))
            result = adapter.run_tests()

            assert result["success"] is True
            # Note: Parsing may not work perfectly in unit tests, but
            # structure is correct
            assert "tests_run" in result
            assert "tests_passed" in result
            assert "tests_failed" in result

    @patch.object(python_adapter, "run_pytest")
    def test_run_tests_timeout(self, mock_run: MagicMock) -> None:
        """Test test execution timeout."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            get_venv_bin_path(project_root).mkdir(parents=True)

            mock_run.side_effect = subprocess.TimeoutExpired("pytest", 30)

            adapter = PythonAdapter(str(project_root))
            result = adapter.run_tests(timeout=30)

            assert result["success"] is False
            output = cast(str, result["output"])
            assert "timeout" in output.lower() or "timed out" in output.lower()
            errors = cast(list[str], result["errors"])
            assert len(errors) > 0

    @patch("cortex.services.framework_adapters.python_adapter.subprocess.run")
    def test_format_code(self, mock_run: MagicMock) -> None:
        """Test code formatting."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            venv_bin = get_venv_bin_path(project_root)
            venv_bin.mkdir(parents=True)
            (venv_bin / "black").touch()
            (venv_bin / "ruff").touch()

            mock_result = MagicMock()
            mock_result.returncode = 0
            mock_result.stdout = "All done!"
            mock_result.stderr = ""
            mock_run.return_value = mock_result

            adapter = PythonAdapter(str(project_root))
            result = adapter.format_code()

            assert result["check_type"] == "format"
            assert result["success"] is True
            errors = cast(list[str], result["errors"])
            assert len(errors) == 0

    @patch("cortex.services.framework_adapters.python_adapter.subprocess.run")
    def test_type_check(self, mock_run: MagicMock) -> None:
        """Test type checking."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            venv_bin = get_venv_bin_path(project_root)
            venv_bin.mkdir(parents=True)
            (venv_bin / "pyright").touch()

            mock_result = MagicMock()
            mock_result.returncode = 0
            mock_result.stdout = "0 errors, 0 warnings"
            mock_result.stderr = ""
            mock_run.return_value = mock_result

            adapter = PythonAdapter(str(project_root))
            result = adapter.type_check()

            assert result["check_type"] == "type_check"
            assert result["success"] is True
            errors = cast(list[str], result["errors"])
            assert len(errors) == 0

    @patch("cortex.services.framework_adapters.python_adapter.subprocess.run")
    def test_fix_errors(self, mock_run: MagicMock) -> None:
        """Test error fixing."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            venv_bin = get_venv_bin_path(project_root)
            venv_bin.mkdir(parents=True)
            (venv_bin / "ruff").touch()
            (venv_bin / "black").touch()
            (venv_bin / "pyright").touch()

            mock_result = MagicMock()
            mock_result.returncode = 0
            mock_result.stdout = "All fixed!"
            mock_result.stderr = ""
            mock_run.return_value = mock_result

            adapter = PythonAdapter(str(project_root))
            result = adapter.fix_errors()

            assert result["check_type"] == "fix_errors"
            assert result["success"] is True

    def test_get_command_raises_when_tool_missing(self) -> None:
        """get_command raises FileNotFoundError when tool not in project or cwd venv."""
        with tempfile.TemporaryDirectory() as tmpdir:
            with chdir(tmpdir):
                adapter = PythonAdapter(tmpdir)
                with pytest.raises(FileNotFoundError) as exc_info:
                    _ = adapter.get_command("ruff")
                assert "ruff not found" in str(exc_info.value)
                assert "run from project root" in str(exc_info.value)

    def test_get_command_uses_cwd_venv_when_project_venv_missing(self) -> None:
        """get_command uses cwd/.venv/bin when project_root has no .venv (MCP fallback)."""
        cwd_venv_bin = get_venv_bin_path(Path.cwd())
        if not (cwd_venv_bin / "ruff").exists():
            pytest.skip(
                reason=(
                    "repo .venv/bin/ruff not present (e.g. minimal CI) "
                    "(ref: cleanup-skipped-legacy-tests)"
                )
            )
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            adapter = PythonAdapter(str(project_root))
            path = adapter.get_command("ruff")
            assert path == str(cwd_venv_bin / "ruff")

    @patch.object(python_adapter, "run_pytest")
    def test_run_tests_failure_populates_errors(self, mock_run: MagicMock) -> None:
        """run_tests populates errors when tests fail but coverage passes."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            venv_bin = get_venv_bin_path(project_root)
            venv_bin.mkdir(parents=True)
            (venv_bin / "pytest").touch()

            mock_result = MagicMock()
            mock_result.returncode = 1
            # One failing test, overall coverage above threshold.
            mock_result.stdout = "1 failed, 1 passed in 1.23s\nTOTAL 95%\n"
            mock_result.stderr = ""
            mock_run.return_value = mock_result

            adapter = PythonAdapter(str(project_root))
            result = adapter.run_tests(coverage_threshold=0.90)

            assert result["success"] is False
            tests_failed = cast(int, result["tests_failed"])
            assert tests_failed >= 1
            errors = cast(list[str], result["errors"])
            assert errors, "errors list should contain structured test failure details"

    def test_collect_test_count_parses_tests_collected_line(self) -> None:
        """_collect_test_count parses 'N tests collected' from collect-only output."""
        with tempfile.TemporaryDirectory() as tmpdir:
            project_root = Path(tmpdir)
            venv_bin = get_venv_bin_path(project_root)
            venv_bin.mkdir(parents=True)
            (venv_bin / "pytest").touch()
            (project_root / "tests").mkdir()
            adapter = PythonAdapter(str(project_root))
            with patch.object(python_adapter, "run_pytest") as mock_run:
                mock_run.return_value = MagicMock(
                    returncode=0,
                    stdout="",
                    stderr="======================== 42 tests collected in 0.5s =========================\n",
                )
                total = adapter._collect_test_count()  # type: ignore[attr-defined]
                assert total == 42

    def test_build_test_command_excludes_slow_tests_by_default(self) -> None:
        """_build_test_command adds -m 'not slow' when include_slow_tests is False."""
        with tempfile.TemporaryDirectory() as tmpdir:
            venv_bin = get_venv_bin_path(Path(tmpdir))
            venv_bin.mkdir(parents=True)
            (venv_bin / "pytest").touch()
            adapter = PythonAdapter(str(tmpdir))
            with patch.object(
                adapter,
                "_has_pytest_xdist",
                return_value=False,
            ):
                cmd_default = adapter._build_test_command(  # type: ignore[attr-defined]
                    0.90, None, include_slow_tests=False
                )
                cmd_include_slow = adapter._build_test_command(  # type: ignore[attr-defined]
                    0.90, None, include_slow_tests=True
                )
            assert "-m" in cmd_default and "not slow" in cmd_default
            assert "-m" not in cmd_include_slow or "not slow" not in cmd_include_slow

    def test_build_test_command_uses_parallel_when_xdist_available(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """_build_test_command adds -n auto when pytest-xdist is available (default)."""
        monkeypatch.delenv("CORTEX_PYTEST_PARALLEL", raising=False)
        with tempfile.TemporaryDirectory() as tmpdir:
            venv_bin = get_venv_bin_path(Path(tmpdir))
            venv_bin.mkdir(parents=True)
            (venv_bin / "pytest").touch()
            adapter = PythonAdapter(str(tmpdir))
            with patch.object(
                adapter,
                "_has_pytest_xdist",
                return_value=True,
            ):
                cmd = adapter._build_test_command(  # type: ignore[attr-defined]
                    0.90, None, include_slow_tests=False
                )
            assert "-n" in cmd and "auto" in cmd

    def test_build_test_command_respects_serial_override(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("CORTEX_PYTEST_PARALLEL", "0")
        adapter = PythonAdapter(str(tmp_path))
        with (
            patch.object(adapter, "get_command", return_value="python3"),
            patch.object(adapter, "_has_pytest_xdist", return_value=True),
            patch.object(python_adapter, "run_pytest") as execute,
        ):
            execute.return_value = subprocess.CompletedProcess([], 0, "", "")
            _ = adapter.run_tests()

        assert "-n" not in execute.call_args.args[0]

    def test_run_tests_with_progress_callback_uses_real_test_counts(
        self, tmp_path: Path
    ) -> None:
        adapter = PythonAdapter(str(tmp_path))
        callback = MagicMock()
        completed = subprocess.CompletedProcess(
            [], 0, "100 passed in 1s\nTOTAL 95%", ""
        )

        with (
            patch.object(adapter, "_has_pytest_xdist", return_value=False),
            patch.object(adapter, "_collect_test_count", return_value=100) as collect,
            patch.object(python_adapter, "run_pytest", return_value=completed) as run,
        ):
            result = adapter.run_tests(progress_callback=callback)

        collect.assert_called_once()
        run.assert_called_once()
        assert run.call_args.args[3:] == (callback, 100)
        assert result.success
        assert result.tests_run == 100

    @pytest.mark.parametrize("streaming", [False, True])
    @pytest.mark.parametrize("unexpected", [False, True])
    def test_python_launch_error_diagnostics(
        self, tmp_path: Path, streaming: bool, unexpected: bool
    ) -> None:
        adapter = PythonAdapter(str(tmp_path))
        error = ValueError("bad arg") if unexpected else OSError("exec failed")
        callback = MagicMock() if streaming else None

        with (
            patch.object(adapter, "_has_pytest_xdist", return_value=False),
            patch.object(adapter, "_collect_test_count", return_value=5),
            patch("subprocess.Popen", side_effect=error),
        ):
            result = adapter.run_tests(progress_callback=callback)

        assert not result.success
        assert not result.execution_uncertain
        assert result.errors == [result.output]
        assert str(error) in result.output
        assert ("Unexpected error" in result.output) is unexpected
        assert ("streaming" in result.output) is (streaming and unexpected)


_PYTEST_TIMEOUT_SCRIPT = '''
import os, subprocess, sys, time
mode = sys.argv[1]
if mode == "early_eof":
    os.close(1)
    os.close(2)
    time.sleep(3)
    os._exit(0)
if mode == "partial":
    print("incomplete", end="", flush=True)
if mode == "inherited":
    holder = """
from pathlib import Path
import time
end = time.monotonic() + 5
while not Path('release').exists() and time.monotonic() < end:
    time.sleep(0.01)
Path('holder-done').touch()
"""
    subprocess.Popen([sys.executable, "-c", holder])
else:
    time.sleep(3)
print()
print("1 passed in 0.1s\\nTOTAL 99%", flush=True)
os._exit(0)
'''

_PYTEST_RESULT_SCRIPT = """
import sys
style = sys.argv[1]
if style == "verbose":
    print("test_a PASSED\\n" * 50, end="")
if style == "failed":
    print("FAILED tests/test_b.py::test_b", file=sys.stderr)
    print("1 failed, 49 passed in 0.1s")
    sys.exit(1)
print("50 passed in 0.1s\\nTOTAL 99%")
"""


def _release_pipe_holder(tmp_path: Path) -> None:
    (tmp_path / "release").touch()
    end = time.monotonic() + 3
    done = tmp_path / "holder-done"
    while not done.exists() and time.monotonic() < end:
        time.sleep(0.01)
    assert done.exists()


@pytest.mark.parametrize("mode", ["silent", "partial", "inherited", "early_eof"])
@pytest.mark.parametrize("streaming", [True, False])
def test_python_output_deadline(tmp_path: Path, mode: str, streaming: bool) -> None:
    """Use finite workers so a broken supervisor cannot hang the test runner."""
    adapter = PythonAdapter(str(tmp_path))
    command = [sys.executable, "-c", _PYTEST_TIMEOUT_SCRIPT, mode]
    callback = MagicMock() if streaming else None

    with (
        patch.object(adapter, "_build_test_command", return_value=command),
        patch.object(adapter, "_collect_test_count", return_value=1) as count,
    ):
        start = time.monotonic()
        try:
            result = adapter.run_tests(timeout=1, progress_callback=callback)
            elapsed = time.monotonic() - start
        finally:
            if mode == "inherited":
                _release_pipe_holder(tmp_path)

    assert not any(t.name == "pytest-progress" for t in threading.enumerate())
    assert count.call_count == int(streaming)
    assert not result.success
    assert "timed out" in result.output
    assert 0.9 <= elapsed < 2.5
    if mode == "partial":
        assert "incomplete" in result.output
    if mode == "inherited":
        assert result.execution_uncertain


def test_pytest_deadline_keeps_discovery_and_wait_on_one_clock() -> None:
    now = 10.0
    budget = PytestDeadline(9, clock=lambda: now)

    now = 12.0
    probe = budget.limited(60)
    assert probe.remaining([]) == 7.0
    now = 18.75
    assert budget.remaining([]) == 0.25
    now = 19.0

    for phase in (probe, budget):
        with pytest.raises(subprocess.TimeoutExpired):
            _ = phase.remaining([])


@pytest.mark.parametrize("selected", [False, True])
@pytest.mark.parametrize("streaming", [False, True])
@pytest.mark.parametrize("style", ["verbose", "quiet", "failed"])
def test_python_progress_preserves_result(
    tmp_path: Path, style: str, streaming: bool, selected: bool
) -> None:
    adapter = PythonAdapter(str(tmp_path))
    updates: list[tuple[int, int]] = []
    command = [sys.executable, "-c", _PYTEST_RESULT_SCRIPT, style]

    def progress(done: int, total: int) -> None:
        updates.append((done, total))

    with (
        patch.object(adapter, "_build_test_command", return_value=command),
        patch.object(adapter, "_collect_test_count", return_value=50),
    ):
        result = adapter.run_tests(
            timeout=5,
            test_filter="test_a" if selected else None,
            progress_callback=progress if streaming else None,
        )

    assert result.success is (style != "failed")
    assert result.tests_run == 50
    assert bool(updates) is streaming
    if style == "failed":
        assert "FAILED tests/test_b.py::test_b" in result.errors
    else:
        assert result.coverage == (None if selected else 0.99)
        if streaming:
            assert updates[-1] == (50, 50)
    assert not any(t.name == "pytest-progress" for t in threading.enumerate())


def test_python_slow_callback_cannot_delay_timeout(tmp_path: Path) -> None:
    release = threading.Event()
    adapter = PythonAdapter(str(tmp_path))
    script = "import time; print('PASSED', flush=True); time.sleep(4)"
    command = [sys.executable, "-c", script]
    updates: list[int] = []

    def blocked(done: int, _total: int) -> None:
        updates.append(done)
        _ = release.wait(4)

    try:
        with (
            patch.object(adapter, "_build_test_command", return_value=command),
            patch.object(adapter, "_collect_test_count", return_value=1),
        ):
            start = time.monotonic()
            result = adapter.run_tests(timeout=1, progress_callback=blocked)
            elapsed = time.monotonic() - start
    finally:
        release.set()
        for thread in threading.enumerate():
            if thread.name == "pytest-progress":
                thread.join(timeout=1)

    assert len(updates) == 1
    assert "timed out" in result.output
    assert elapsed < 2.5
    assert not any(t.name == "pytest-progress" for t in threading.enumerate())


def test_python_heartbeat_stops_on_timeout(tmp_path: Path) -> None:
    callback = MagicMock()
    command = [sys.executable, "-c", "import time; time.sleep(5)"]

    with (
        patch.object(python_test_process, "_PROGRESS_HEARTBEAT_SECONDS", 0.05),
        pytest.raises(PytestTimeout),
    ):
        _ = python_test_process.run_pytest(
            command, tmp_path, PytestDeadline(1), callback, 10
        )

    assert callback.call_count >= 2
    callback.assert_called_with(0, 10)
    assert not any(t.name == "pytest-progress" for t in threading.enumerate())


def test_python_callback_error_does_not_stop_collection(tmp_path: Path) -> None:
    command = [sys.executable, "-c", "print('test_a PASSED')"]
    callback = MagicMock(side_effect=RuntimeError("callback failed"))

    with patch.object(python_test_process.logger, "warning") as warning:
        completed = python_test_process.run_pytest(
            command, tmp_path, PytestDeadline(None), callback, 1
        )

    warning.assert_called_once_with("Test progress delivery failed")
    callback.assert_called_once()
    assert "PASSED" in completed.stdout
    assert completed.returncode == 0


_IGNORE_TERMINATE = """
import os, signal, time
from pathlib import Path
def ignore(*args):
    Path('terminated').touch()
signal.signal(signal.SIGTERM, ignore)
Path('launcher').write_text(str(os.getpid()))
time.sleep(6)
"""


def test_python_timeout_kills_only_launcher(tmp_path: Path) -> None:
    command = [sys.executable, "-c", _IGNORE_TERMINATE]
    sentinel = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(6)"])
    try:
        started = time.monotonic()
        with pytest.raises(PytestTimeout):
            _ = python_test_process.run_pytest(command, tmp_path, PytestDeadline(1))

        assert time.monotonic() - started < 2.5
        assert (tmp_path / "terminated").exists()
        assert sentinel.poll() is None
        launcher = int((tmp_path / "launcher").read_text())
        with pytest.raises(ChildProcessError):
            _ = os.waitpid(launcher, os.WNOHANG)
    finally:
        sentinel.kill()
        _ = sentinel.wait(timeout=2)


@pytest.mark.parametrize("outcome", ["verified", "denied", "live", "unavailable"])
def test_python_timeout_requires_proof_after_reap(outcome: str) -> None:
    process = MagicMock()
    process.poll.return_value = None
    process.wait.return_value = -signal.SIGTERM
    if outcome == "denied":
        process.terminate.side_effect = PermissionError
    if outcome == "live":
        process.wait.side_effect = subprocess.TimeoutExpired("pytest", 1)
    verifier = MagicMock(return_value=True)
    deadline = time.monotonic() + 1

    verified = cancel_pytest(
        process, deadline, None if outcome == "unavailable" else verifier
    )

    assert verified is (outcome == "verified")
    assert verifier.call_count == int(verified)
    assert process.kill.call_count == int(outcome == "live")
    if outcome == "live":
        # BELIEF: The second wait is the bounded post-kill reap.
        assert 0 <= process.wait.call_args.kwargs["timeout"] <= 1


@pytest.mark.parametrize("failure", ["signal", "timeout"])
def test_interrupted_discovery_stops_before_test_execution(
    tmp_path: Path, failure: str
) -> None:
    adapter = PythonAdapter(str(tmp_path))
    command = ["pytest", "--collect-only"]
    interrupted = subprocess.CompletedProcess(command, -9, "", "")
    timeout = subprocess.TimeoutExpired(command, 1) if failure == "timeout" else None

    with patch.object(
        python_adapter, "run_pytest", side_effect=timeout, return_value=interrupted
    ) as run:
        result = adapter.run_tests(
            timeout=1, test_filter="example", progress_callback=MagicMock()
        )

    run.assert_called_once()
    assert "--collect-only" in run.call_args.args[0]
    assert not result.success
    assert result.execution_uncertain


def test_output_read_failure_is_uncertain(tmp_path: Path) -> None:
    adapter = PythonAdapter(str(tmp_path))
    command = [sys.executable, "-c", "import time; time.sleep(4)"]

    with (
        patch.object(adapter, "_build_test_command", return_value=command),
        patch("selectors.DefaultSelector", side_effect=OSError("pipe unavailable")),
    ):
        result = adapter.run_tests(timeout=2)

    assert not result.success
    assert "pipe unavailable" in result.output
    assert result.execution_uncertain


def test_zero_budget_never_launches_or_claims_uncertainty(tmp_path: Path) -> None:
    adapter = PythonAdapter(str(tmp_path))

    with patch("subprocess.Popen") as launch:
        result = adapter.run_tests(test_filter="example", timeout=0)

    launch.assert_not_called()
    assert not result.success
    assert "timed out" in result.output
    assert not result.execution_uncertain
