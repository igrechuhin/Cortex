"""Exercise ordered commit recovery through the public quality-gate handler."""

import asyncio
import json
import os
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from cortex.core.execution_env import LocalExecutionEnvironment
from cortex.core.models import ModelDict
from cortex.core.quality_gate_config import SwiftTestOutput
from cortex.core.usage_context import set_current_project_root
from cortex.tools.execution import pre_commit_durable_commit as durable
from cortex.tools.execution.pre_commit_ordered_receipt import receipt_path
from cortex.tools.execution.pre_commit_zero_arg_tools import run_quality_gate_with_env
from cortex.tools.execution.session_paths import session_dir

# AI: Recovery can launch two detached workers while the full suite runs in parallel.
pytestmark = pytest.mark.timeout(60)
WORKER_WAIT_SECONDS = 25

RUN = "b010cd780dab"
WORKER = """
from contextlib import ExitStack
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cortex.services.framework_adapters.base import CheckResult, TestResult
from cortex.tools.execution import pre_commit_durable_commit as durable
from cortex.tools.execution import pre_commit_ordered as ordered
from cortex.tools.execution import pre_commit_worker as worker

def green(*args, **kwargs):
    return CheckResult(check_type="fixture", success=True, output="passed")

def suite(*args, **kwargs):
    with Path(".git/suites").open("a") as stream:
        stream.write("full pass\\n")
    return TestResult(success=True, tests_run=2, tests_passed=2, tests_failed=0,
                      coverage=1.0, pass_rate=1.0, output="passed", errors=[])

def report(*args, **kwargs):
    if args[3].get("commit_sha"):
        raise OSError("fixture could not publish the final result")
    return publish(*args, **kwargs)

def record(path, receipt):
    if receipt.commit_sha is not None:
        raise OSError("fixture could not record the committed SHA")
    return write_receipt(path, receipt)

publish = worker._write_success_result
write_receipt = durable.write_receipt
adapter = SimpleNamespace(project_root=Path.cwd(), type_check=green)
with ExitStack() as stack:
    for name in ("_format", "_lint", "_script", "_docs", "execute_structural_quality",
                 "run_static_parity", "run_build_parity"):
        stack.enter_context(patch.object(ordered, name, green))
    stack.enter_context(patch.object(ordered, "_run_tests", suite))
    stack.enter_context(patch.object(worker, "check_descriptive_names", green))
    scenario = os.environ["CORTEX_TEST_COMMIT_RECOVERY"]
    language = "swift" if scenario == "swift-markdown" else "python"
    stack.enter_context(patch.object(worker, "_resolve_ordered_adapter",
                                     return_value=(adapter, language)))
    if scenario not in ("real-markdown", "swift-markdown"):
        stack.enter_context(patch.object(worker, "run_markdown_lint",
                                         return_value={"files_with_errors": 0}))
    if scenario == "report-failure":
        stack.enter_context(patch.object(worker, "_write_success_result", report))
    if scenario == "receipt-update-failure":
        stack.enter_context(patch.object(durable, "write_receipt", record))
    worker.main()
"""


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", *args], cwd=root, encoding="utf-8", timeout=10
    ).strip()


def _prepare(root: Path) -> Path:
    _ = _git(root, "init", "-q")
    _ = _git(root, "config", "user.name", "Test")
    _ = _git(root, "config", "user.email", "test@example.invalid")
    _ = _git(root, "config", "commit.gpgSign", "false")
    _ = (root / ".gitignore").write_text(
        "/.cortex/.session/\n/.cortex/wal/\n/fixture-input\n"
    )
    _ = (root / "source.py").write_text("value = 1\n")
    _ = _git(root, "add", ".gitignore", "source.py")
    _ = _git(root, "commit", "-qm", "Initial state")
    _ = (root / "source.py").write_text("value = 2\n")
    _ = _git(root, "add", "source.py")
    _ = (root / "fixture-input").write_text("input 1")
    telemetry = root / SwiftTestOutput.TOOL_WAL
    telemetry.parent.mkdir(parents=True)
    _ = telemetry.write_text("Initial telemetry\n")
    return _prepare_commit_task(root)


def _prepare_commit_task(root: Path) -> Path:
    session = session_dir(root) / RUN / "commit"
    session.mkdir(parents=True)
    _ = (session / "pipeline.json").write_text(
        json.dumps(
            {
                "session_id": RUN,
                "pipeline": "commit",
                "phases": {
                    name: {"status": "complete", "phase_status": "completed"}
                    for name in ("preflight", "docs", "candidate")
                },
            }
        )
    )
    task = session / "checks-task.json"
    _write_task(root, task)
    return task


def _write_task(
    root: Path, task: Path, *, job_id: str | None = None, timeout: int = 180
) -> None:
    _ = task.write_text(
        json.dumps(
            {
                "gate_intent": "run-ordered-commit",
                "candidate_tree": _git(root, "write-tree"),
                "commit_message": "Verified fixture",
                "commit_job_id": job_id,
                "test_timeout": timeout,
            }
        )
    )


@pytest.fixture
def prepared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[Path, Path]]:
    task = _prepare(tmp_path)
    _ = (tmp_path / ".git" / "worker.py").write_text(WORKER)
    build = durable.build_worker_cmd

    def fixture_worker(*args: object, **kwargs: object) -> list[str]:
        cmd = build(*args, **kwargs)  # type: ignore[arg-type]
        return [sys.executable, ".git/worker.py", *cmd[3:]]

    monkeypatch.setattr(durable, "build_worker_cmd", fixture_worker)
    monkeypatch.setenv("CORTEX_PIPELINE_SESSION_ID", RUN)
    monkeypatch.setenv("CORTEX_TEST_COMMIT_RECOVERY", "git-failure")
    set_current_project_root(tmp_path)
    try:
        yield tmp_path, task
    finally:
        set_current_project_root(None)


def _reject_first_git_commit(root: Path, *, always: bool = False) -> None:
    hook = root / ".git" / "hooks" / "pre-commit"
    exit_status = "exit 1" if always else "exit 0"
    _ = hook.write_text(
        f"#!/bin/sh\nif test -f .git/hook-attempted; then {exit_status}; fi\n"
        + "touch .git/hook-attempted\nexit 1\n"
    )
    hook.chmod(0o755)


async def _gate() -> ModelDict:
    return await run_quality_gate_with_env(MagicMock(), LocalExecutionEnvironment())


async def _wait_for_initial_failure(root: Path) -> tuple[Path, str]:
    launched = await _gate()
    job = launched.get("job_id")
    assert launched["status"] == "running" and isinstance(job, str), launched
    path = durable.ordered_commit_result_path(session_dir(root), job)
    deadline = time.monotonic() + WORKER_WAIT_SECONDS
    while time.monotonic() < deadline:
        envelope = json.loads(path.read_bytes())
        if envelope.get("status") == "error":
            return path, job
        assert envelope.get("status") in {"reserved", "running"}, envelope
        await asyncio.sleep(0.03)
    pytest.fail(path.read_text())


async def _poll() -> ModelDict:
    deadline = time.monotonic() + WORKER_WAIT_SECONDS
    while time.monotonic() < deadline:
        result = await _gate()
        if result.get("status") != "running":
            return result
        await asyncio.sleep(0.15)
    pytest.fail("Ordered commit did not settle")


def _assert_suite_count(root: Path, count: int) -> None:
    assert (root / ".git" / "suites").read_text().splitlines() == ["full pass"] * count


@pytest.mark.parametrize(
    "drift",
    [
        "none",
        "branch",
        "input",
        "environment",
        "budget",
        "missing",
        "corrupt",
        "stale",
        "old-receipt",
    ],
)
async def test_ordered_commit_retries_only_verified_final_step(
    prepared: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, drift: str
) -> None:
    root, task = prepared
    _reject_first_git_commit(root)
    tree = _git(root, "write-tree")
    path, job = await _wait_for_initial_failure(root)
    _change_retry_inputs(root, task, path, job, monkeypatch, drift)
    if drift == "none":
        _ = await asyncio.gather(_gate(), _gate())

    result = await _poll()

    assert result.get("status") == "success", result
    assert result.get("job_id") == job
    assert result.get("commit_sha") == _git(root, "rev-parse", "HEAD")
    assert result.get("committed_tree") == tree
    assert result.get("reused_ordered_verification") is (drift == "none")
    _assert_suite_count(root, 1 if drift == "none" else 2)


def _change_retry_inputs(
    root: Path,
    task: Path,
    path: Path,
    job: str,
    monkeypatch: pytest.MonkeyPatch,
    drift: str,
) -> None:
    _write_task(root, task, job_id=job, timeout=181 if drift == "budget" else 180)
    receipt = receipt_path(path)
    if drift == "none":
        telemetry = root / SwiftTestOutput.TOOL_WAL
        _ = telemetry.write_text("MCP poll telemetry\n")
    if drift == "branch":
        _ = _git(root, "branch", "-m", "new-branch")
    if drift == "input":
        ignored = root / "fixture-input"
        before = ignored.stat()
        _ = ignored.write_text("input 2")
        os.utime(ignored, ns=(before.st_atime_ns, before.st_mtime_ns))
    if drift == "environment":
        monkeypatch.setenv("CORTEX_TEST_ENVIRONMENT_DRIFT", "changed")
    if drift == "missing":
        receipt.unlink()
    if drift == "corrupt":
        _ = receipt.write_text("{")
    if drift in ("stale", "old-receipt"):
        _degrade_receipt(receipt, drift)


def _degrade_receipt(path: Path, drift: str) -> None:
    payload = json.loads(path.read_bytes())
    if drift == "stale":
        payload["verified_at"] = time.time() - 3600
    else:
        payload["version"] = 1
    _ = path.write_text(json.dumps(payload))


@pytest.mark.parametrize(
    "scenario",
    ["report-failure", "receipt-update-failure", "lost-report"],
)
async def test_ordered_commit_recovers_report_without_second_git_commit(
    prepared: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, scenario: str
) -> None:
    root, _ = prepared
    worker_failure = "report-failure" if scenario == "lost-report" else scenario
    monkeypatch.setenv("CORTEX_TEST_COMMIT_RECOVERY", worker_failure)
    path, job = await _wait_for_initial_failure(root)
    sha = _git(root, "rev-parse", "HEAD")
    if scenario == "lost-report":
        path.unlink()

    result = await _poll()

    assert result.get("status") == "success", result
    assert result.get("job_id") == job
    assert result.get("commit_sha") == sha == _git(root, "rev-parse", "HEAD")
    assert result.get("recovered_commit_report") is True
    assert _git(root, "rev-list", "--count", "HEAD") == "2"
    _assert_suite_count(root, 1)


async def test_ordered_commit_retry_stops_after_second_git_failure(
    prepared: tuple[Path, Path],
) -> None:
    root, _ = prepared
    _reject_first_git_commit(root, always=True)
    _ = await _wait_for_initial_failure(root)

    result = await _poll()

    assert result.get("status") == "error", result
    assert (await _gate()).get("status") == "error"
    assert _git(root, "rev-list", "--count", "HEAD") == "1"
    _assert_suite_count(root, 1)


@pytest.mark.parametrize("scenario", ["docs", "invalid_markdown", "mixed"])
async def test_ordered_commit_classifies_and_checks_staged_documentation(
    prepared: tuple[Path, Path],
    monkeypatch: pytest.MonkeyPatch,
    scenario: str,
) -> None:
    root, task = prepared
    if scenario != "mixed":
        _ = _git(
            root, "restore", "--source=HEAD", "--staged", "--worktree", "source.py"
        )
    plan, roadmap = _stage_documentation(root, broken=scenario == "invalid_markdown")
    _write_task(root, task)
    tree = _git(root, "write-tree")
    parent = _git(root, "rev-parse", "HEAD")
    monkeypatch.setenv("CORTEX_TEST_COMMIT_RECOVERY", "real-markdown")

    result = await _poll()

    if scenario == "invalid_markdown":
        assert result["first_blocking_check"] == "markdown", result
        assert _git(root, "rev-parse", "HEAD") == parent
        assert not (root / ".git" / "suites").exists()
        return
    assert result.get("commit_sha") == _git(root, "rev-parse", "HEAD"), result
    assert result.get("committed_tree") == tree
    if scenario == "mixed":
        assert result["full_suite_validated"] is True
        _assert_suite_count(root, 1)
    else:
        _assert_documentation_commit(result, root, [roadmap, plan])


def _assert_documentation_commit(
    result: ModelDict, root: Path, paths: list[str]
) -> None:
    assert result["commit_scope"] == "documentation_only"
    assert result["documentation_paths"] == paths
    assert result["coverage_scope"] == result["test_scope"] == "not_applicable"
    assert result["full_suite_validated"] is False
    assert not (root / ".git" / "suites").exists()


def _stage_swift_with_old_report(root: Path, *, tracked: bool) -> None:
    report = root / "research" / "old-report.md"
    report.parent.mkdir()
    _ = report.write_text(
        "# Old report\n\n[Execution events](execution-events.jsonl)\n"
    )
    ignore = root / ".gitignore"
    _ = ignore.write_text(ignore.read_text() + "/research/execution-events.jsonl\n")
    _ = _git(root, "add", str(report), str(ignore))
    _ = _git(root, "commit", "-qm", "Previous report", "--", str(report), str(ignore))
    _ = _git(root, "restore", "--source=HEAD", "--staged", "--worktree", "source.py")
    _ = (root / "Strategy.swift").write_text("let strategy = 1\n")
    _ = _git(root, "add", "Strategy.swift")
    target = report.with_name("execution-events.jsonl")
    _ = target.write_text("{}\n")
    if tracked:
        _ = ignore.write_text(
            ignore.read_text() + "!/research/execution-events.jsonl\n"
        )
        _ = _git(root, "add", str(ignore), str(target))


@pytest.mark.parametrize("tracked", [False, True])
async def test_ordered_swift_commit_checks_links_in_unchanged_reports(
    prepared: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch, tracked: bool
) -> None:
    root, task = prepared
    _stage_swift_with_old_report(root, tracked=tracked)
    _write_task(root, task)
    staged = _git(root, "diff", "--cached", "--name-only").splitlines()
    assert "research/old-report.md" not in staged
    parent = _git(root, "rev-parse", "HEAD")
    tree = _git(root, "write-tree")
    monkeypatch.setenv("CORTEX_TEST_COMMIT_RECOVERY", "swift-markdown")

    result = await _poll()

    if tracked:
        assert result.get("committed_tree") == tree, result
        _assert_suite_count(root, 1)
    else:
        assert result["first_blocking_check"] == "markdown", result
        assert "research/old-report.md:3: broken link target" in str(result), result
        assert _git(root, "rev-parse", "HEAD") == parent
        assert not (root / ".git" / "suites").exists()


def _stage_documentation(root: Path, *, broken: bool) -> tuple[str, str]:
    plan = ".cortex/plans/documentation-fixture.md"
    roadmap = ".cortex/memory-bank/roadmap.md"
    for name in (plan, roadmap):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
    suffix = "\n# Disallowed second heading\n" if broken else ""
    _ = (root / plan).write_text(
        "---\ntitle: Documentation fixture\nstatus: PENDING\n---\n\n## Goal\n" + suffix
    )
    _ = (root / roadmap).write_text(
        f"<!-- memory_type: roadmap -->\n# Roadmap\n\n- Plan: {plan}\n"
    )
    _ = _git(root, "add", plan, roadmap)
    return plan, roadmap
