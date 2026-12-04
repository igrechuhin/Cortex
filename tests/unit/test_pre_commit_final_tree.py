"""Tests for the opt-in commit staged candidate verifier."""

import json
import subprocess
import sys
import time
from pathlib import Path
from typing import cast

import pytest

from cortex.tools.execution import pre_commit_durable_commit as durable_commit
from cortex.tools.execution.pre_commit_final_ref_guard import commit_verified_tree
from cortex.tools.execution.pre_commit_final_tree import (
    FinalGateAuthority,
    FinalGateState,
    FinalGateTransition,
    FinalSwiftResult,
    StagedCandidate,
    capture_staged_candidate,
)
from cortex.tools.execution.session_paths import session_dir

RUN = "123456789abc"
RUNTIME_OUTPUTS = (
    ".cortex/experience/experience.db",
    ".cortex/memory-bank/log.md",
    ".cortex/temporal.db",
)


def _result(**changes: object) -> FinalSwiftResult:
    payload: dict[str, object] = {
        "checks_passed": True,
        "full_suite": True,
        "reused_tests": False,
        "tests_executed": 20,
        "tests_failed": 0,
        "coverage": 0.93,
        "required_coverage": 0.9,
    }
    return FinalSwiftResult.model_validate(payload | changes)


def test_receipt_is_bound_to_run_candidate_and_live_server() -> None:
    """Reject forged or stale results even when they were once green."""
    candidate = StagedCandidate(root="/repo", head="commit", index_hash="a" * 64)
    changed = candidate.model_copy(update={"index_hash": "b" * 64})
    authority = FinalGateAuthority()
    receipt = authority.issue(RUN, candidate, candidate, _result())
    assert receipt is not None
    data, signature = receipt
    assert authority.verify(RUN, candidate, data, signature)
    assert not authority.verify(RUN, candidate, data + " ", signature)
    assert not authority.verify("0" * 12, candidate, data, signature)
    assert not authority.verify(RUN, changed, data, signature)
    assert not FinalGateAuthority().verify(RUN, candidate, data, signature)
    assert authority.issue(RUN, candidate, changed, _result()) is None


@pytest.mark.parametrize(
    "fields",
    [
        {"checks_passed": False},
        {"full_suite": False},
        {"reused_tests": True},
        {"tests_executed": 0},
        {"tests_failed": 1},
        {"coverage": 0.89},
    ],
)
def test_no_receipt_for_incomplete_or_failed_worker(fields: dict[str, object]) -> None:
    """Selected, reused or failed tests cannot authorize a final commit."""
    candidate = StagedCandidate(root="/repo", head="commit", index_hash="a" * 64)
    assert (
        FinalGateAuthority().issue(RUN, candidate, candidate, _result(**fields)) is None
    )


def _run_git(root: Path, *args: str) -> None:
    _ = subprocess.run(
        ["git", *args], cwd=root, check=True, capture_output=True, timeout=10
    )


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    _run_git(tmp_path, "init")
    _ = (tmp_path / "input.swift").write_text("// source")
    _run_git(tmp_path, "add", "--", "input.swift")
    _run_git(
        tmp_path,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "--no-gpg-sign",
        "-m",
        "initial",
    )
    return tmp_path


def test_stage_capture_requires_exact_clean_candidate(repo: Path) -> None:
    """Changing unstaged bytes or adding an untracked input rejects capture."""
    base = capture_staged_candidate(repo)
    _ = (repo / "input.swift").write_text("// revised")
    with pytest.raises(ValueError, match="unstaged change: 'input.swift'"):
        _ = capture_staged_candidate(repo)
    _run_git(repo, "add", "--", "input.swift")
    assert capture_staged_candidate(repo) != base
    _ = (repo / "new.swift").write_text("// untracked")
    with pytest.raises(ValueError, match="untracked"):
        _ = capture_staged_candidate(repo)


def test_stage_capture_rejects_assume_unchanged(repo: Path) -> None:
    """Git index flags cannot conceal direct edits to candidate files."""
    _run_git(repo, "update-index", "--assume-unchanged", "input.swift")
    with pytest.raises(ValueError, match="masked"):
        _ = capture_staged_candidate(repo)


def _stage_runtime_output(repo: Path, name: str) -> Path:
    path = repo / name
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text("staged output\n")
    _run_git(repo, "add", "-f", "--", name)
    return path


@pytest.mark.parametrize("name", RUNTIME_OUTPUTS)
def test_runtime_output_drift_keeps_exact_index_identity(repo: Path, name: str) -> None:
    """Ignore live output bytes, not a subsequent change to their staged blobs."""
    path = _stage_runtime_output(repo, name)
    candidate = capture_staged_candidate(repo)
    _ = path.write_text("different runtime output\n")
    assert capture_staged_candidate(repo) == candidate
    _run_git(repo, "add", "--", name)
    revised = capture_staged_candidate(repo)
    assert revised.index_hash != candidate.index_hash
    assert revised.tree != candidate.tree


@pytest.mark.parametrize("replacement", ["missing", "symlink"])
def test_runtime_output_rejects_replacement(repo: Path, replacement: str) -> None:
    """The runtime exception cannot hide a deleted path or a new symlink."""
    name = ".cortex/memory-bank/log.md"
    path = _stage_runtime_output(repo, name)
    path.unlink()
    if replacement == "symlink":
        path.symlink_to(repo / "input.swift")
    with pytest.raises(ValueError, match="unstaged change: .*memory-bank/log"):
        _ = capture_staged_candidate(repo)


def test_runtime_output_exception_does_not_cover_other_memory_files(repo: Path) -> None:
    """Preserve the usual stop on edits to actual documentation inputs."""
    runtime_log = _stage_runtime_output(repo, ".cortex/memory-bank/log.md")
    plan_context = _stage_runtime_output(repo, ".cortex/memory-bank/activeContext.md")
    _ = runtime_log.write_text("append operation\n")
    _ = plan_context.write_text("unstaged document change\n")
    with pytest.raises(ValueError, match="activeContext.md"):
        _ = capture_staged_candidate(repo)


@pytest.mark.asyncio
async def test_transition_runs_once_and_authorizes_only_the_final_candidate(
    repo: Path,
) -> None:
    """A deferred guard cannot commit and later staged edits invalidate success."""
    gate = FinalGateTransition(RUN, repo, FinalGateAuthority())
    calls = 0

    async def invoke() -> FinalSwiftResult:
        nonlocal calls
        calls += 1
        assert gate.state is FinalGateState.RUNNING
        assert not gate.permits_commit()
        return _result()

    assert gate.state is FinalGateState.TESTS_DEFERRED
    assert not gate.permits_commit()
    assert await gate.run(invoke)
    assert gate.permits_commit()
    assert not await gate.run(invoke)
    assert calls == 1
    _ = (repo / "input.swift").write_text("// after")
    _run_git(repo, "add", "--", "input.swift")
    assert not gate.permits_commit()


@pytest.mark.asyncio
async def test_transition_rejects_worker_crash_or_candidate_drift(repo: Path) -> None:
    """Authority cannot be issued after a crash or intervening tracked write."""
    gate = FinalGateTransition(RUN, repo, FinalGateAuthority())

    async def crash() -> FinalSwiftResult:
        raise RuntimeError("worker crashed")

    with pytest.raises(RuntimeError, match="crashed"):
        _ = await gate.run(crash)
    assert gate.state is FinalGateState.FAILED
    assert not gate.permits_commit()
    gate = FinalGateTransition(RUN, repo, FinalGateAuthority())

    async def drift() -> FinalSwiftResult:
        _ = (repo / "input.swift").write_text("// during")
        _run_git(repo, "add", "--", "input.swift")
        return _result()

    assert not await gate.run(drift)
    assert gate.state is FinalGateState.FAILED
    assert not gate.permits_commit()


@pytest.mark.parametrize("drift", [False, True])
def test_atomic_commit_checks_after_native_git_hooks(
    repo: Path, drift: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject a normal pre-commit hook that changes the tested index before the ref moves."""
    _require_reference_hook(repo)
    _run_git(repo, "config", "user.name", "Test")
    _run_git(repo, "config", "user.email", "test@example.invalid")
    _run_git(repo, "config", "commit.gpgSign", "false")
    _ = (repo / "input.swift").write_text("// staged")
    _run_git(repo, "add", "--", "input.swift")
    candidate = capture_staged_candidate(repo)
    assert candidate.branch and candidate.tree
    import_path = repo / ".git" / "hook-import-check"
    import_path.mkdir()
    _ = (import_path / "cortex.py").write_text('raise RuntimeError("Cortex imported")')
    monkeypatch.setenv("PYTHONPATH", str(import_path))
    if drift:
        _install_index_changing_hook(repo)
        with pytest.raises(subprocess.CalledProcessError):
            _ = commit_verified_tree(
                repo, candidate.branch, candidate.head, candidate.tree, "guard"
            )
        assert capture_staged_candidate(repo).head == candidate.head
    else:
        revision = commit_verified_tree(
            repo, candidate.branch, candidate.head, candidate.tree, "guard"
        )
        assert revision != candidate.head
        assert capture_staged_candidate(repo).tree == candidate.tree


def _require_reference_hook(root: Path) -> None:
    result = subprocess.run(
        [
            "git",
            "-c",
            "hook.probe.event=reference-transaction",
            "-c",
            "hook.probe.command=true",
            "hook",
            "list",
            "reference-transaction",
        ],
        cwd=root,
        check=False,
        capture_output=True,
        timeout=10,
    )
    if result.returncode != 0 or b"probe" not in result.stdout.splitlines():
        pytest.skip("Git lacks command-scoped reference hooks; see git-hook")


def _install_index_changing_hook(root: Path) -> None:
    hook = root / ".git" / "hooks" / "pre-commit"
    _ = hook.write_text(
        "#!/bin/sh\nprintf '%s\\n' '// drifted' > input.swift\ngit add -- input.swift\n"
    )
    hook.chmod(0o755)


def _prepare_ordered_commit(repo: Path) -> tuple[StagedCandidate, Path]:
    _require_reference_hook(repo)
    _run_git(repo, "config", "user.name", "Test")
    _run_git(repo, "config", "user.email", "test@example.invalid")
    _run_git(repo, "config", "commit.gpgSign", "false")
    _ = (repo / ".git" / "info" / "exclude").write_text("/.cortex/.session/\n")
    _ = (repo / "input.swift").write_text("// prepared")
    _run_git(repo, "add", "--", "input.swift")
    for name in RUNTIME_OUTPUTS:
        _ = _stage_runtime_output(repo, name)
    candidate = capture_staged_candidate(repo)
    session = session_dir(repo) / RUN / "commit"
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
    return candidate, session / "checks-task.json"


def _write_commit_task(task: Path, candidate: StagedCandidate, job: str | None) -> None:
    payload = {
        "gate_intent": "run-ordered-commit",
        "candidate_tree": candidate.tree,
        "commit_message": "verified fixture",
        "commit_job_id": job,
    }
    _ = task.write_text(json.dumps(payload))


_ORDERED_WORKER_FIXTURE = r"""
import time
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from cortex.services.framework_adapters.base import CheckResult, TestResult
from cortex.tools.execution import pre_commit_ordered as ordered
from cortex.tools.execution import pre_commit_worker as worker


def _pass_check(*args, **kwargs):
    return CheckResult(check_type="fixture", success=True, output="fixture check")


def _format(*args, **kwargs):
    failed = Path("input.swift").read_text() == "// needs formatting"
    return CheckResult(check_type="format", success=not failed, output="fixture format")


def _suite(*args, **kwargs):
    with Path(".git/suite-invocations").open("a") as stream:
        stream.write("full suite\n")
    deadline = time.monotonic() + 30
    marker = Path(".git/caller-returned")
    while not marker.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    passed = marker.exists() and not Path(".git/fail-tests").exists()
    return TestResult(
        success=passed, tests_run=1, tests_passed=int(passed),
        tests_failed=int(not passed), coverage=1.0, pass_rate=float(passed),
        output="fixture suite", errors=[] if passed else ["failed fixture suite"],
    )


adapter = SimpleNamespace(project_root=Path.cwd(), type_check=_pass_check)
with ExitStack() as stack:
    for check in ("_lint", "_script", "_docs", "execute_structural_quality"):
        stack.enter_context(patch.object(ordered, check, _pass_check))
    stack.enter_context(patch.object(ordered, "_format", _format))
    stack.enter_context(patch.object(ordered, "run_static_parity", lambda root: None))
    stack.enter_context(patch.object(ordered, "run_build_parity", lambda root: None))
    stack.enter_context(patch.object(ordered, "_run_tests", _suite))
    stack.enter_context(patch.object(worker, "check_descriptive_names", _pass_check))
    stack.enter_context(patch.object(
        worker, "_resolve_ordered_adapter", return_value=(adapter, "swift")
    ))
    stack.enter_context(patch.object(
        worker, "run_markdown_lint", return_value={"files_with_errors": 0}
    ))
    worker.main()
"""

_ORDERED_CALLER_FIXTURE = f"""
import asyncio
import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch
from cortex.core.execution_env import LocalExecutionEnvironment
from cortex.core.usage_context import set_current_project_root
from cortex.tools.execution import pre_commit_durable_commit as durable

os.environ["CORTEX_PIPELINE_SESSION_ID"] = {RUN!r}
set_current_project_root(Path.cwd())
from cortex.tools.execution.pre_commit_zero_arg_tools import run_quality_gate_with_env
build = durable.build_worker_cmd

def instrument(*args, **kwargs):
    cmd = build(*args, **kwargs)
    return [sys.executable, ".git/ordered-fixture.py", *cmd[3:]]

with patch.object(durable, "build_worker_cmd", instrument):
    result = asyncio.run(run_quality_gate_with_env(MagicMock(), LocalExecutionEnvironment()))
    print(json.dumps(result), flush=True)
"""


def _write_ordered_fixture_scripts(repo: Path) -> list[str]:
    root = repo / ".git"
    worker = root / "ordered-fixture.py"
    _ = worker.write_text(_ORDERED_WORKER_FIXTURE)
    caller = root / "ordered-caller.py"
    _ = caller.write_text(_ORDERED_CALLER_FIXTURE)
    return [sys.executable, str(caller)]


def _call_gate(cmd: list[str], repo: Path) -> dict[str, object]:
    result: object = json.loads(
        subprocess.check_output(cmd, cwd=repo, text=True, timeout=15)
    )
    assert isinstance(result, dict)
    return cast(dict[str, object], result)


def _assert_parallel_retry(
    cmd: list[str], repo: Path, launched: dict[str, object]
) -> None:
    with subprocess.Popen(cmd, cwd=repo, stdout=subprocess.PIPE, text=True) as retry:
        concurrent = json.loads(
            subprocess.check_output(cmd, cwd=repo, text=True, timeout=15)
        )
        duplicate = json.loads(retry.communicate(timeout=15)[0])
    for result in (concurrent, duplicate):
        assert result["status"] == "running"
        assert result["job_id"] == launched["job_id"]
        assert result["preflight_passed"] is True


def _release_ordered_suite(cmd: list[str], repo: Path, outcome: str) -> None:
    root = repo / ".git"
    deadline = time.monotonic() + 10
    while not (root / "suite-invocations").exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert (root / "suite-invocations").exists()
    assert _call_gate(cmd, repo)["current_check"] == "tests"
    # The triggering interpreter has exited before the suite is allowed to pass.
    for name in RUNTIME_OUTPUTS:
        _ = (repo / name).write_text("runtime output during worker\n")
    if outcome == "changed-index":
        _ = (repo / "input.swift").write_text("// different staged candidate")
        _run_git(repo, "add", "--", "input.swift")
    if outcome == "failed-tests":
        (root / "fail-tests").touch()
    (root / "caller-returned").touch()


def _poll_ordered_commit(cmd: list[str], repo: Path) -> dict[str, object]:
    deadline = time.monotonic() + 15
    result = _call_gate(cmd, repo)
    while result["status"] == "running" and time.monotonic() < deadline:
        result = _call_gate(cmd, repo)
    return result


def _assert_ordered_commit_result(
    repo: Path,
    candidate: StagedCandidate,
    launched: dict[str, object],
    result: dict[str, object],
    outcome: str,
) -> None:
    current = capture_staged_candidate(repo)
    if outcome == "success":
        assert result["status"] == "success", result
        assert result["job_id"] == launched["job_id"]
        assert result["committed_tree"] == candidate.tree
        assert result["commit_sha"] == current.head
        assert result["commit_sha"] != candidate.head
        for name in RUNTIME_OUTPUTS:
            blob = subprocess.check_output(
                ["git", "show", f"HEAD:{name}"], cwd=repo, timeout=10
            )
            assert blob == b"staged output\n"
            assert (repo / name).read_text() == "runtime output during worker\n"
    else:
        assert result["status"] == "error", result
        assert current.head == candidate.head
        assert "commit_sha" not in result
    assert (repo / ".git" / "suite-invocations").read_text().splitlines() == [
        "full suite"
    ]


@pytest.mark.timeout(45)
@pytest.mark.parametrize("outcome", ["success", "failed-tests", "changed-index"])
def test_ordered_commit_survives_caller_exit(repo: Path, outcome: str) -> None:
    """Fresh callers reconnect to one native worker and the original commit."""
    candidate, task = _prepare_ordered_commit(repo)
    command = _write_ordered_fixture_scripts(repo)
    _write_commit_task(task, candidate, None)
    for name in RUNTIME_OUTPUTS:
        _ = (repo / name).write_text("runtime output before launch\n")
    launched = _call_gate(command, repo)
    assert launched["status"] == "running", launched
    job = launched["job_id"]
    assert isinstance(job, str)
    _write_commit_task(task, candidate, "wrong-job")
    assert _call_gate(command, repo)["status"] == "error"
    _write_commit_task(task, candidate, job)
    _assert_parallel_retry(command, repo, launched)
    _release_ordered_suite(command, repo, outcome)
    result = _poll_ordered_commit(command, repo)
    _assert_ordered_commit_result(repo, candidate, launched, result, outcome)


@pytest.mark.timeout(45)
def test_ordered_commit_rechecks_repaired_candidate(repo: Path) -> None:
    """An early failure can be repaired and rerun through the same gate."""
    _, task = _prepare_ordered_commit(repo)
    command = _write_ordered_fixture_scripts(repo)
    source = repo / "input.swift"
    _ = source.write_text("// needs formatting")
    _run_git(repo, "add", "--", source.name)
    _write_commit_task(task, capture_staged_candidate(repo), None)
    failed = _poll_ordered_commit(command, repo)

    assert failed["first_blocking_check"] == "format", failed
    assert "commit_sha" not in failed
    assert not (repo / ".git" / "suite-invocations").exists()

    _ = source.write_text("// formatted")
    _run_git(repo, "add", "--", source.name)
    repaired = capture_staged_candidate(repo)
    _write_commit_task(task, repaired, None)
    launched = _call_gate(command, repo)

    assert launched["status"] == "running", launched
    assert launched["job_id"] != failed["job_id"]
    _release_ordered_suite(command, repo, "success")
    _assert_ordered_commit_result(
        repo, repaired, launched, _poll_ordered_commit(command, repo), "success"
    )


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("root", "/another"),
        ("branch", "refs/heads/another"),
        ("head", "another"),
        ("index_hash", "b" * 64),
        ("tree", "another"),
    ],
)
def test_ordered_commit_rejects_drift(
    tmp_path: Path, field: str, value: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    candidate = StagedCandidate(
        root=str(tmp_path),
        head="head",
        index_hash="a" * 64,
        tree="tree",
        branch="refs/heads/main",
    )
    request = durable_commit.OrderedCommitRequest(
        candidate=candidate, message="authorized", deadline=time.time() + 60
    )

    def changed(_root: Path) -> StagedCandidate:
        return candidate.model_copy(update={field: value})

    monkeypatch.setattr(durable_commit, "capture_staged_candidate", changed)
    with pytest.raises(ValueError, match="candidate changed"):
        request.check_candidate(tmp_path)


def test_ordered_commit_rejects_expired_attempt(tmp_path: Path) -> None:
    candidate = StagedCandidate(root=str(tmp_path), head="head", index_hash="a" * 64)
    request = durable_commit.OrderedCommitRequest(
        candidate=candidate, message="authorized", deadline=time.time() - 1
    )
    with pytest.raises(ValueError, match="attempt expired"):
        request.check_candidate(tmp_path)
