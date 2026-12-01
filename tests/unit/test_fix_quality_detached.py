"""Tests for the detached fix-quality pipeline.

Covers:
- worker finalization: durable errors and preserved consumer outcomes
- spawn_detached_fix_worker: result path uses fix prefix
- start_fix_job_impl: always clears prior result and spawns fresh
- build_fix_worker_cmd: correct argv
"""

from __future__ import annotations

import argparse
import json
from contextlib import nullcontext
from pathlib import Path
from typing import cast
from unittest.mock import patch

import pytest

from cortex.core.execution_env import LocalExecutionEnvironment
from cortex.core.models import ModelDict
from cortex.core.plan_acceptance import acceptance_error
from cortex.tools.execution import pre_commit_fix_worker as worker
from cortex.tools.execution.pre_commit_fix_quality import (
    FixQualityResult,
    apply_memory_bank_lint_autofix,
    parse_fix_envelope,
)

# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def test_missing_plan_stub_waits_for_acceptance(tmp_path: Path) -> None:
    target = tmp_path / ".cortex/plans/missing-plan.md"
    with patch(
        "cortex.tools.execution.pre_commit_fix_quality._extract_missing_plan_paths_from_findings",
        return_value=[target],
    ):
        changed = apply_memory_bank_lint_autofix(tmp_path)

    assert changed == [".cortex/plans/missing-plan.md"]
    content = target.read_text(encoding="utf-8")
    assert "status: PENDING" in content
    assert "acceptance_baseline: pending" in content
    assert acceptance_error(content)


def _completed_envelope(
    results: dict[str, object] | None = None,
    files_modified: list[str] | None = None,
    markdown_result: dict[str, object] | None = None,
) -> ModelDict:
    """Build a completed-status envelope for tests."""
    inner: dict[str, object] = {
        "results": results or {},
        "files_modified": files_modified or [],
    }
    envelope: dict[str, object] = {
        "version": 1,
        "status": "completed",
        "result": inner,
    }
    if markdown_result is not None:
        envelope["markdown_result"] = markdown_result
    return cast(ModelDict, envelope)


def _error_envelope(error: str, status: str = "error") -> ModelDict:
    """Build an error/timeout-status envelope."""
    return cast(
        ModelDict,
        {"version": 1, "status": status, "error": error},
    )


def _full_results_dict(
    errors: list[str] | None = None,
    warnings: list[str] | None = None,
    files_modified: list[str] | None = None,
    files_formatted: int = 0,
) -> dict[str, object]:
    """Build the nested results dict inside an envelope."""
    return {
        "fix_errors": {
            "errors": errors or [],
            "warnings": warnings or [],
            "files_modified": files_modified or [],
        },
        "format": {"files_formatted": files_formatted},
        "type_check": {"errors": [], "warnings": []},
    }


# ---------------------------------------------------------------------------
# _parse_fix_envelope
# ---------------------------------------------------------------------------


class TestParseFixEnvelope:
    """Unit tests for the envelope parser (no I/O)."""

    def test_success_envelope_returns_valid_json(self) -> None:
        envelope = _completed_envelope(
            results=_full_results_dict(
                errors=["E1"],
                warnings=["W1"],
                files_modified=["a.py"],
                files_formatted=2,
            ),
            files_modified=["a.py"],
            markdown_result={
                "success": True,
                "files_fixed": 1,
                "results": [{"file": "README.md", "fixed": True}],
            },
        )
        out = parse_fix_envelope(envelope)
        result = FixQualityResult(**json.loads(out))
        assert result.status.value == "success"
        assert result.errors_fixed == 1
        assert result.warnings_fixed == 1
        assert result.formatting_issues_fixed == 2
        assert result.markdown_issues_fixed == 1
        assert "a.py" in result.files_modified
        assert "README.md" in result.files_modified

    def test_error_envelope_returns_error_json(self) -> None:
        envelope = _error_envelope("worker crashed")
        data = json.loads(parse_fix_envelope(envelope))
        assert data["status"] == "error"
        assert "error_type" in data

    def test_timeout_envelope_returns_error_json(self) -> None:
        envelope = _error_envelope("Timeout after 960s", status="timeout")
        data = json.loads(parse_fix_envelope(envelope))
        assert data["status"] == "error"

    def test_empty_result_returns_zero_counts(self) -> None:
        envelope = _completed_envelope()
        result = FixQualityResult(**json.loads(parse_fix_envelope(envelope)))
        assert result.status.value == "success"
        assert result.errors_fixed == 0
        assert result.markdown_issues_fixed == 0

    def test_no_markdown_result_is_handled(self) -> None:
        envelope = _completed_envelope(results={}, files_modified=[])
        data = json.loads(parse_fix_envelope(envelope))
        assert data["status"] == "success"
        assert data["markdown_issues_fixed"] == 0

    def test_parse_fix_envelope_override_files_modified(self) -> None:
        envelope = _completed_envelope(
            results=_full_results_dict(),
            files_modified=["noise.md"],
        )
        out = parse_fix_envelope(
            envelope,
            files_modified_override=["actual.py", "actual_test.py"],
        )
        data = json.loads(out)
        assert data["status"] == "success"
        assert data["files_modified"] == ["actual.py", "actual_test.py"]


# Worker finalization preserves the consumer result before publishing completion.


def test_finalization_preserves_stats_issues_and_tracked_delta(tmp_path: Path) -> None:
    from cortex.tools.execution.pre_commit_fix_quality import finalize_autofix_result

    envelope = _completed_envelope(
        results=_full_results_dict(errors=["E1"], warnings=["W1"], files_formatted=2),
        files_modified=["noise.md"],
        markdown_result={"success": True, "files_fixed": 1, "results": []},
    )
    module = "cortex.tools.execution.pre_commit_fix_quality"
    with (
        patch(f"{module}.get_tracked_git_changes", return_value={"dirty.py", "fix.py"}),
        patch(
            f"{module}._run_synapse_formatter_autofix", return_value="formatter failed"
        ),
        patch(f"{module}.apply_memory_bank_lint_autofix", return_value=["roadmap.md"]),
        patch(f"{module}.collect_git_diff_text", return_value=""),
    ):
        result = finalize_autofix_result(tmp_path, envelope, {"dirty.py"})

    assert result["files_modified"] == ["fix.py", "roadmap.md"]
    assert result["errors_fixed"] == 1
    assert result["warnings_fixed"] == 2
    assert result["formatting_issues_fixed"] == 2
    assert result["markdown_issues_fixed"] == 1
    remaining = cast(list[str], result["remaining_issues"])
    assert "formatter failed" in remaining
    assert any("errors remain" in issue for issue in remaining)


def test_worker_retains_raw_results_when_finalization_fails(tmp_path: Path) -> None:
    result_path = tmp_path / "result.json"
    checks = {"results": _full_results_dict(errors=["E1"])}
    markdown: dict[str, object] = {"success": True, "files_fixed": 1, "results": []}
    args = argparse.Namespace(
        project_root=str(tmp_path),
        result_file=str(result_path),
        include_markdown_fix=True,
    )
    with (
        patch.object(worker, "_parse_fix_worker_args", return_value=args),
        patch.object(worker, "worker_lease", return_value=nullcontext()),
        patch.object(worker, "get_tracked_git_changes", return_value=set()),
        patch.object(worker, "_run_fix_checks", return_value=checks),
        patch.object(worker, "run_markdown_fix", return_value=markdown),
        patch.object(
            worker, "finalize_autofix_result", side_effect=RuntimeError("disk")
        ),
        pytest.raises(SystemExit) as exited,
    ):
        worker.main()

    retained = json.loads(result_path.read_text())
    assert exited.value.code == 1
    assert retained["status"] == "error"
    assert retained["autofix_pending"] is True
    assert retained["error"] == "disk"
    assert retained["result"] == checks
    assert retained["markdown_result"] == markdown


def test_worker_publishes_completion_only_after_all_mutations(tmp_path: Path) -> None:
    result_path = tmp_path / "result.json"
    source = tmp_path / "fixed.py"
    args = argparse.Namespace(
        project_root=str(tmp_path),
        result_file=str(result_path),
        include_markdown_fix=False,
    )

    def mutate(root: Path) -> list[str]:
        assert json.loads(result_path.read_text())["status"] == "running"
        _ = source.write_text("fixed")
        return ["fixed.py"]

    module = "cortex.tools.execution.pre_commit_fix_quality"
    with (
        patch.object(worker, "_parse_fix_worker_args", return_value=args),
        patch.object(worker, "worker_lease", return_value=nullcontext()),
        patch.object(worker, "get_tracked_git_changes", return_value=set()),
        patch.object(worker, "_run_fix_checks", return_value={"results": {}}),
        patch(f"{module}._run_synapse_formatter_autofix", return_value=None),
        patch(f"{module}.get_tracked_git_changes", return_value=set()),
        patch(f"{module}.apply_memory_bank_lint_autofix", side_effect=mutate),
        patch(f"{module}.collect_git_diff_text", return_value=""),
    ):
        worker.main()

    retained = json.loads(result_path.read_text())
    assert retained["status"] == "completed"
    assert retained["autofix_pending"] is True
    assert retained["autofix_result"]["files_modified"] == ["fixed.py"]
    assert source.read_text() == "fixed"


# ---------------------------------------------------------------------------
# spawn_detached_fix_worker -- result path uses fix prefix
# ---------------------------------------------------------------------------


class TestSpawnDetachedFixWorker:
    """Tests for spawn_detached_fix_worker."""

    def test_result_path_uses_fix_prefix(self, tmp_path: Path) -> None:
        from cortex.tools.execution.pre_commit_detached import spawn_detached_fix_worker

        with patch(
            "cortex.tools.execution.pre_commit_detached.spawn_detached_process"
        ) as mock_spawn:
            mock_spawn.return_value = 12345
            rp = spawn_detached_fix_worker(
                tmp_path,
                include_markdown_fix=False,
                args_hash="abc123",
                env=LocalExecutionEnvironment(),
            )
        assert "pre_commit_fix_result_" in rp.name
        assert "abc123" in rp.name

    def test_no_fix_prefix_in_read_only_results(self, tmp_path: Path) -> None:
        from cortex.tools.execution.pre_commit_process import pre_commit_result_path
        from cortex.tools.execution.session_paths import session_dir

        rp = pre_commit_result_path(session_dir(tmp_path), "abc123")
        assert "pre_commit_fix_result_" not in rp.name


# ---------------------------------------------------------------------------
# start_fix_job_impl -- always clears and spawns fresh
# ---------------------------------------------------------------------------


class TestStartFixJobImpl:
    """Tests for start_fix_job_impl."""

    def test_clears_prior_result_before_spawning(self, tmp_path: Path) -> None:
        from cortex.tools.execution.pre_commit_detached import (
            fix_args_hash,
            fix_result_path,
            start_fix_job_impl,
        )
        from cortex.tools.execution.session_paths import session_dir

        args_hash = fix_args_hash(include_markdown_fix=False)
        rp = fix_result_path(session_dir(tmp_path), args_hash)
        rp.parent.mkdir(parents=True, exist_ok=True)
        _ = rp.write_text('{"status":"completed"}')
        assert rp.exists()
        with patch(
            "cortex.tools.execution.pre_commit_detached.spawn_detached_fix_worker"
        ) as mock_spawn:
            mock_spawn.return_value = rp
            result = start_fix_job_impl(
                tmp_path,
                include_markdown_fix=False,
                env=LocalExecutionEnvironment(),
            )
        assert not rp.exists()
        assert result["status"] == "started"

    def test_returns_started_status(self, tmp_path: Path) -> None:
        from cortex.tools.execution.pre_commit_detached import start_fix_job_impl

        with patch(
            "cortex.tools.execution.pre_commit_detached.spawn_detached_fix_worker"
        ) as mock_spawn:
            mock_spawn.return_value = tmp_path / "result.json"
            result = start_fix_job_impl(
                tmp_path,
                include_markdown_fix=True,
                env=LocalExecutionEnvironment(),
            )
        assert result["status"] == "started"
        assert "job_id" in result


# ---------------------------------------------------------------------------
# build_fix_worker_cmd
# ---------------------------------------------------------------------------


class TestBuildFixWorkerCmd:
    """Tests for build_fix_worker_cmd."""

    def test_includes_fix_worker_module(self, tmp_path: Path) -> None:
        from cortex.tools.execution.pre_commit_process import build_fix_worker_cmd

        rp = tmp_path / "result.json"
        cmd = build_fix_worker_cmd(tmp_path, rp, include_markdown_fix=False)
        assert "pre_commit_fix_worker" in " ".join(cmd)
        assert str(rp) in cmd
        assert str(tmp_path) in cmd

    def test_include_markdown_fix_flag_added(self, tmp_path: Path) -> None:
        from cortex.tools.execution.pre_commit_process import build_fix_worker_cmd

        rp = tmp_path / "result.json"
        cmd_with = build_fix_worker_cmd(tmp_path, rp, include_markdown_fix=True)
        cmd_without = build_fix_worker_cmd(tmp_path, rp, include_markdown_fix=False)
        assert "--include-markdown-fix" in cmd_with
        assert "--include-markdown-fix" not in cmd_without
