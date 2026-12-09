"""Detached pre-commit pipeline worker.

Standalone script that runs pre-commit checks in its own process,
independent of the MCP server lifetime. Results are written atomically
to a JSON file that the MCP tool polls for.

Usage:
    python -m cortex.tools.execution.pre_commit_worker \
        --checks format type_check tests \
        --result-file /path/to/result.json \
        --project-root /path/to/project
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import cast

from cortex.core.models import JsonDict, ModelDict, OperationStatus
from cortex.core.path_resolver import (
    augmented_environ_with_project_venv_bins,
)
from cortex.services.framework_adapters.base import (
    CheckResult,
    FrameworkAdapter,
    TestResult,
)
from cortex.services.language_detector import LanguageInfo
from cortex.services.language_quality_router import LanguageQualityRouter
from cortex.tools.execution import pre_commit_test_reuse
from cortex.tools.execution.pre_commit_descriptive_names import (
    DESCRIPTIVE_NAMES_CHECK,
    check_descriptive_names,
)
from cortex.tools.execution.pre_commit_documentation import (
    DocumentationCommitVerdict,
    documentation_commit_paths,
)
from cortex.tools.execution.pre_commit_durable_commit import (
    OrderedCommitFinalizationError,
    OrderedCommitRequest,
    commit_progress,
    complete_ordered_commit,
    finalize_ordered_commit,
    reusable_ordered_receipt,
)
from cortex.tools.execution.pre_commit_helpers_models import (
    CheckStats,
    PreCommitCheck,
    QualityCheckResult,
)
from cortex.tools.execution.pre_commit_markdown_tool import MarkdownToolError
from cortex.tools.execution.pre_commit_ordered import (
    OrderedGate,
    run_ordered_worker_checks,
)
from cortex.tools.execution.pre_commit_ordered_receipt import receipt_path
from cortex.tools.execution.pre_commit_preflight_helpers import (
    markdown_preflight_passed,
    swift_test_preflight,
)
from cortex.tools.execution.pre_commit_rumdl_resolve import (
    markdown_rumdl_argv,
)
from cortex.tools.execution.pre_commit_submodule_guard import (
    GITIGNORED_STAGED_REMEDIATION,
    check_staged_gitignored,
    precommit_block_response,
)
from cortex.tools.execution.pre_commit_test_scope import (
    describe_test_scope,
    validate_test_filter,
)
from cortex.tools.execution.pre_commit_tools_run_helpers import (
    build_pre_commit_response,
)
from cortex.tools.execution.pre_commit_workspace import (
    worker_completion_attempt,
    worker_lease,
    worker_owner,
)
from cortex.tools.execution.swift_commit_tests import (
    SwiftPreflightTests,
    swift_preflight_tests,
)
from cortex.tools.files.markdown_lint_core import get_all_markdown_files_for_lint

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
)
logger = logging.getLogger(__name__)


def write_status(
    result_path: Path,
    status: str,
    pid: int,
    quality_gate: bool = False,
    *,
    started_at: float | None = None,
    current_check: str | None = None,
) -> None:
    """Write a running/error status marker atomically."""
    data: dict[str, object] = {
        "version": 1,
        "status": status,
        "started_at": time.time() if started_at is None else started_at,
        "pid": pid,
    }
    if quality_gate:
        data["quality_gate_pending"] = True
    if current_check is not None:
        data["current_check"] = current_check
    atomic_write(result_path, data)


def atomic_write(result_path: Path, data: dict[str, object]) -> None:
    """Write JSON atomically via tmp file + rename."""
    from cortex.tools.execution.pre_commit_final_worker_proof import attach_worker_proof

    owner = worker_owner()
    if owner:
        data = {**data, "owner": owner}
        if data.get("status") == "completed":
            attempt = worker_completion_attempt()
            if attempt is not None:
                data["workspace_completion_attempt"] = attempt
    attach_worker_proof(result_path, data)
    result_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        dir=str(result_path.parent), suffix=".tmp", prefix=".worker_"
    )
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(data, f)
        os.replace(tmp, str(result_path))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def resolve_adapter_worker(
    project_root: str,
) -> dict[str, object] | tuple[FrameworkAdapter, LanguageInfo]:
    """Resolve language and adapter in worker. Returns error dict or (adapter, language_info)."""
    from cortex.tools.execution.pre_commit_helpers_language import (
        detect_or_use_language,
    )

    lang_result = detect_or_use_language(None, project_root)
    if isinstance(lang_result, str):
        return {"status": OperationStatus.ERROR.value, "error": lang_result}
    language_info, root_to_use = lang_result
    adapter = LanguageQualityRouter.get_adapter(language_info.language, root_to_use)
    if adapter is None:
        return {
            "status": OperationStatus.ERROR.value,
            "error": f"Unsupported language: {language_info.language}",
        }
    return (adapter, language_info)


def _build_response_dict(
    results: dict[str, CheckResult | TestResult | QualityCheckResult],
    stats: CheckStats,
    language: str,
) -> dict[str, object]:
    """Build pre-commit response dict from results and stats."""
    return cast(
        dict[str, object],
        build_pre_commit_response(results, stats, language),
    )


def _execute_checks_and_build_response(
    adapter: FrameworkAdapter,
    language_info: LanguageInfo,
    checks_to_perform: list[PreCommitCheck],
    strict_mode: bool,
    timeout: int,
    coverage_threshold: float,
    test_filter: str | None = None,
) -> dict[str, object]:
    """Run execute_all_checks and build_pre_commit_response; return result dict."""
    from cortex.tools.execution.pre_commit_tools_run_helpers import (
        execute_all_checks,
    )

    results: dict[str, CheckResult | TestResult | QualityCheckResult]
    results, stats = execute_all_checks(
        adapter,
        language_info.language,
        checks_to_perform,
        strict_mode,
        timeout,
        coverage_threshold,
        test_filter=test_filter,
    )
    return _build_response_dict(results, stats, language_info.language)


def _run_checks_core(
    adapter: FrameworkAdapter,
    language_info: LanguageInfo,
    checks: list[str],
    strict_mode: bool,
    timeout: int,
    coverage_threshold: float,
    test_filter: str | None = None,
) -> dict[str, object]:
    """Execute checks and build response dict."""
    from cortex.tools.execution.pre_commit_helpers import (
        determine_checks_to_perform,
    )

    checks_to_perform = determine_checks_to_perform(checks)
    return _execute_checks_and_build_response(
        adapter,
        language_info,
        checks_to_perform,
        strict_mode,
        timeout,
        coverage_threshold,
        **({"test_filter": test_filter} if test_filter is not None else {}),
    )


def _all_checks_skipped_response(skipped: dict[str, str]) -> dict[str, object]:
    """Build a passing response for the case where every check was skipped."""
    return {
        "status": OperationStatus.SUCCESS.value,
        "success": True,
        "checks_performed": [],
        "results": {},
        "total_errors": 0,
        "total_warnings": 0,
        "files_modified": [],
        "skipped_checks": sorted(skipped),
        "skip_details": [
            f"{name}: {reason}" for name, reason in sorted(skipped.items())
        ],
    }


def _run_checks(
    project_root: str,
    checks: list[str],
    timeout: int,
    coverage_threshold: float,
    strict_mode: bool,
    test_filter: str | None = None,
) -> dict[str, object]:
    """Run pre-commit checks synchronously, return result dict.

    Checks whose inputs are unchanged since the persisted Phase A fingerprint
    are skipped individually; the rest still run.
    """
    test_filter = validate_test_filter(test_filter)
    to_run, skipped = _checks_to_run(project_root, checks, test_filter)
    # AI: determine_checks_to_perform() expands an empty list to DEFAULT_CHECKS,
    # so an all-skipped run must short-circuit instead of falling through.
    if checks and not to_run:
        return _all_checks_skipped_response(skipped)
    resolved = resolve_adapter_worker(project_root)
    if isinstance(resolved, dict):
        return resolved
    adapter, language_info = resolved
    result = _run_checks_core(
        adapter,
        language_info,
        to_run,
        strict_mode,
        timeout,
        coverage_threshold,
        **({"test_filter": test_filter} if test_filter is not None else {}),
    )
    describe_test_scope(cast(ModelDict, result), test_filter)
    _describe_skipped_checks(result, skipped)
    return result


def _checks_to_run(
    project_root: str, checks: list[str], test_filter: str | None
) -> tuple[list[str], dict[str, str]]:
    """Skip fingerprint-unchanged checks; a selection never reuses fingerprints."""
    from cortex.tools.execution.pre_commit_final_worker_proof import challenge_id
    from cortex.tools.execution.pre_commit_test_reuse import test_lane_active

    if test_filter is not None or test_lane_active() or challenge_id() is not None:
        return checks, {}
    from cortex.tools.execution.pre_commit_dirty_state import (
        partition_skippable_checks,
    )

    to_run, skipped = partition_skippable_checks(Path(project_root), checks)
    if skipped:
        logger.info("Skipping unchanged checks: %s", sorted(skipped))
    return to_run, skipped


def _describe_skipped_checks(
    result: dict[str, object], skipped: dict[str, str]
) -> None:
    """Preserve the reasons for fingerprint-based skips in worker receipts."""
    if skipped:
        result["skipped_checks"] = sorted(skipped)
        result["skip_details"] = [
            f"{name}: {reason}" for name, reason in sorted(skipped.items())
        ]


def collect_pre_commit_markdown_paths(
    root: Path, max_files: int | None = None
) -> list[str]:
    """Use the complete shared owned-Markdown scope for the detached worker."""
    return [str(path) for path in get_all_markdown_files_for_lint(root, max_files)]


def _rumdl_result_from_completed_process(
    proc: subprocess.CompletedProcess[str],
) -> dict[str, object]:
    """Map a completed rumdl process to the coarse worker result shape."""
    if proc.returncode == 0:
        return {"files_with_errors": 0, "status": OperationStatus.SUCCESS.value}
    return {
        "files_with_errors": 1,
        "status": OperationStatus.ERROR.value,
        "output": (proc.stdout + "\n" + proc.stderr)[:2000],
    }


def _run_subprocess_attempt(
    attempt: list[str],
    env: dict[str, str],
    root: Path,
) -> dict[str, object] | None:
    """Run one rumdl invocation; return result dict or None on FileNotFoundError."""
    try:
        proc = subprocess.run(
            attempt,
            capture_output=True,
            text=True,
            cwd=str(root),
            env=env,
            timeout=120,
        )
    except FileNotFoundError:
        return None
    except subprocess.TimeoutExpired:
        return {
            "files_with_errors": 1,
            "status": OperationStatus.ERROR.value,
            "error": "timeout",
        }
    except OSError as e:
        return {
            "files_with_errors": 0,
            "status": OperationStatus.ERROR.value,
            "error": str(e),
        }
    return _rumdl_result_from_completed_process(proc)


def run_markdownlint_subprocess(
    root: Path, cmd: list[str], md_files: list[str]
) -> dict[str, object]:
    """Run rumdl markdown lint and return result dict.

    The detached worker only needs a coarse signal for the commit pipeline:
    whether any Markdown files have lint errors. We therefore treat any
    non-zero rumdl exit code as at least one file with errors.
    """
    if not md_files:
        return {"files_with_errors": 0}
    env = augmented_environ_with_project_venv_bins(root)
    result = _run_subprocess_attempt(cmd + md_files, env, root)
    if result is not None:
        return result
    return {
        "files_with_errors": 0,
        "status": OperationStatus.ERROR.value,
        "error": "Approved rumdl executable is unavailable; no alternate route was attempted",
    }


def run_markdown_lint(
    project_root: str, *, required_paths: tuple[str, ...] = ()
) -> dict[str, object]:
    """Run rumdl in check-only mode, return result dict."""
    root = Path(project_root).resolve()
    try:
        cmd = markdown_rumdl_argv(root, with_fix=False)
    except MarkdownToolError as exc:
        return {
            "files_with_errors": 0,
            "status": OperationStatus.ERROR.value,
            "error": str(exc),
        }
    md_files = collect_pre_commit_markdown_paths(root)
    if {str(root / path) for path in required_paths}.difference(md_files):
        raise ValueError("The owned Markdown scope omits staged documentation")
    # AI: Relative links can change when archive targets are restored without
    # changing the Markdown bytes. Cached file results cannot prove those links.
    cmd = [*cmd, "--no-cache"]
    logger.info("markdown lint rumdl argv=%s md_files=%d", cmd, len(md_files))
    return run_markdownlint_subprocess(root, cmd, md_files)


def _parse_worker_args() -> argparse.Namespace:
    """Parse command-line arguments for the detached worker."""
    parser = argparse.ArgumentParser(description="Detached pre-commit worker")
    _ = parser.add_argument("--checks", nargs="*", default=[])
    _ = parser.add_argument(
        "--ordered-gate", type=OrderedGate, choices=list(OrderedGate)
    )
    _ = parser.add_argument("--phase", choices=["A", "B", "full"], default=None)
    _ = parser.add_argument("--timeout", type=int, default=300)
    _ = parser.add_argument("--coverage-threshold", type=float, default=0.9)
    _ = parser.add_argument("--test-filter", default=None)
    _ = parser.add_argument("--strict", action="store_true")
    _ = parser.add_argument("--include-markdown-lint", action="store_true")
    _ = parser.add_argument("--quality-gate", action="store_true")
    _ = parser.add_argument("--gate-test-intent", default=None)
    _ = parser.add_argument("--authorized-commit", default=None)
    _ = parser.add_argument("--result-file", required=True)
    _ = parser.add_argument("--project-root", required=True)
    return parser.parse_args()


def _write_success_result(
    result_path: Path,
    started: float,
    pid: int,
    checks_result: dict[str, object],
    markdown_result: dict[str, object] | None,
    quality_gate: bool = False,
) -> None:
    """Write completed result atomically."""
    output: dict[str, object] = {
        "version": 1,
        "status": "completed",
        "started_at": started,
        "completed_at": time.time(),
        "pid": pid,
        "result": checks_result,
    }
    if quality_gate:
        output["quality_gate_pending"] = True
    if markdown_result is not None:
        output["markdown_result"] = markdown_result
    atomic_write(result_path, output)


def _gitignored_staged_block_response(ignored: list[str]) -> dict[str, object]:
    """Build a pre-commit-shaped error dict for gitignored files in staging."""
    paths_str = ", ".join(ignored)
    return {
        "status": OperationStatus.ERROR.value,
        "preflight_passed": False,
        "checks_performed": ["staged_gitignored"],
        "results": {
            "staged_gitignored": {
                "check_type": "staged_gitignored",
                "success": False,
                "output": f"Gitignored files are staged: {paths_str}",
                "errors": [f"Cannot commit gitignored file: {p}" for p in ignored]
                + [GITIGNORED_STAGED_REMEDIATION],
            }
        },
        "total_errors": len(ignored),
        "total_warnings": 0,
        "success": False,
        "staged_gitignored_files": ignored,
    }


def _write_early_exit_result(
    result_path: Path,
    started: float,
    pid: int,
    result: dict[str, object],
    log_message: str,
    quality_gate: bool = False,
) -> None:
    _write_success_result(result_path, started, pid, result, None, quality_gate)
    logger.info("%s", log_message)


def _maybe_write_early_exit(
    args: argparse.Namespace,
    result_path: Path,
    started: float,
    pid: int,
    quality_gate: bool = False,
) -> bool:
    ignored = check_staged_gitignored(Path(args.project_root))
    if ignored:
        _write_early_exit_result(
            result_path,
            started,
            pid,
            _gitignored_staged_block_response(ignored),
            f"Worker stopped early: gitignored files in staging: {', '.join(ignored)}",
            quality_gate,
        )
        return True
    blocked = precommit_block_response(Path(args.project_root))
    if blocked is not None:
        _write_early_exit_result(
            result_path,
            started,
            pid,
            cast(dict[str, object], blocked),
            "Worker stopped early: submodule hygiene check failed",
            quality_gate,
        )
        return True
    return False


def _ordered_commit_request(args: argparse.Namespace) -> OrderedCommitRequest | None:
    raw_commit = getattr(args, "authorized_commit", None)
    if raw_commit is None:
        return None
    if args.ordered_gate is not OrderedGate.COMMIT or args.test_filter is not None:
        raise ValueError("An ordered commit requires the worker-selected test scope")
    request = OrderedCommitRequest.model_validate_json(raw_commit)
    if (request.timeout, request.coverage_threshold) != (
        args.timeout,
        args.coverage_threshold,
    ):
        raise ValueError("The ordered commit verification settings changed")
    return request


def _run_worker_once(
    args: argparse.Namespace,
    result_path: Path,
    started: float,
    pid: int,
    quality_gate: bool = False,
) -> None:
    """Run checks and write success result; raises on failure."""
    commit = _ordered_commit_request(args)
    on_check = (
        commit_progress(result_path, started, pid, quality_gate) if commit else None
    )
    if commit is not None and on_check is not None:
        on_check("candidate")
        commit.check_candidate(Path(args.project_root))
    if _maybe_write_early_exit(args, result_path, started, pid, quality_gate):
        return
    if commit is not None and on_check is not None:
        checks_result, markdown_result = _run_authorized_commit(
            args, result_path, commit, on_check
        )
    else:
        checks_result, markdown_result = _run_worker_checks(
            args, result_path, quality_gate
        )
    if commit is None or "commit_sha" not in checks_result:
        _write_success_result(
            result_path, started, pid, checks_result, markdown_result, quality_gate
        )
    else:
        _publish_commit_result(result_path, started, pid, checks_result, commit)
    logger.info("Worker completed in %.1fs", time.time() - started)


def _publish_commit_result(
    path: Path,
    started: float,
    pid: int,
    result: dict[str, object],
    commit: OrderedCommitRequest,
) -> None:
    try:
        _write_success_result(path, started, pid, result, None)
    except OSError as exc:
        raise OrderedCommitFinalizationError(exc, commit.recovery) from exc


def _run_authorized_commit(
    args: argparse.Namespace,
    result_path: Path,
    commit: OrderedCommitRequest,
    on_check: Callable[[str], None],
) -> tuple[dict[str, object], dict[str, object] | None]:
    """Recover only the last step, or run every ordered check again."""
    root = Path(args.project_root)
    inputs = commit.observe_inputs(include_products=commit.recovery)
    if receipt := reusable_ordered_receipt(result_path, commit, inputs):
        on_check("git_commit")
        return (
            finalize_ordered_commit(root, commit, result_path, receipt, reused=True),
            None,
        )
    receipt_path(result_path).unlink(missing_ok=True)
    paths = documentation_commit_paths(root, commit.candidate)
    documentation = (
        DocumentationCommitVerdict(documentation_paths=paths) if paths else None
    )
    checks, markdown = _run_worker_checks(
        args, result_path, args.quality_gate, on_check, documentation=documentation
    )
    if checks.get("success") is True:
        on_check("git_commit")
    completed = complete_ordered_commit(
        root, commit, result_path, checks, markdown, inputs
    )
    return completed, markdown


def _resolve_ordered_adapter(
    root: str,
) -> dict[str, object] | tuple[FrameworkAdapter, str]:
    resolved = resolve_adapter_worker(root)
    if isinstance(resolved, dict):
        return resolved
    adapter, language = resolved
    return adapter, language.language


def _descriptive_names_failure(check: CheckResult) -> dict[str, object]:
    stats = CheckStats(
        total_errors=len(check.errors),
        total_warnings=0,
        checks_performed=[DESCRIPTIVE_NAMES_CHECK],
    )
    result: dict[str, object] = dict(
        build_pre_commit_response({DESCRIPTIVE_NAMES_CHECK: check}, stats, "unknown")
    )
    result.update(
        first_blocking_check=DESCRIPTIVE_NAMES_CHECK, full_suite_validated=False
    )
    return result


def _run_worker_checks(
    args: argparse.Namespace,
    result_path: Path,
    quality_gate: bool,
    on_check: Callable[[str], None] | None = None,
    *,
    documentation: DocumentationCommitVerdict | None = None,
) -> tuple[dict[str, object], dict[str, object] | None]:
    """Check names before handing off to either worker dispatch path."""
    ordered = getattr(args, "ordered_gate", None)
    if ordered in (OrderedGate.MARKDOWN, OrderedGate.DOCS) or not (
        quality_gate or isinstance(ordered, OrderedGate)
    ):
        return _run_worker_checks_after_names(args, result_path, quality_gate, on_check)

    if on_check is not None:
        on_check(DESCRIPTIVE_NAMES_CHECK)
    check = check_descriptive_names(
        Path(args.project_root), staged=ordered == OrderedGate.COMMIT
    )
    if not check.success:
        return _descriptive_names_failure(check), None

    result, markdown = _run_worker_checks_after_names(
        args, result_path, quality_gate, on_check, documentation=documentation
    )
    if isinstance(checks := result.get("checks_performed"), list):
        result["checks_performed"] = [DESCRIPTIVE_NAMES_CHECK, *checks]
    if isinstance(details := result.get("results"), dict):
        result["results"] = {
            DESCRIPTIVE_NAMES_CHECK: check.model_dump(mode="json"),
            **details,
        }
    return result, markdown


def _run_ordered_checks(
    args: argparse.Namespace,
    on_check: Callable[[str], None] | None,
    documentation: DocumentationCommitVerdict | None,
) -> tuple[dict[str, object], dict[str, object] | None]:
    commit = _ordered_commit_request(args)
    return run_ordered_worker_checks(
        args,
        _resolve_ordered_adapter,
        run_markdown_lint,
        on_check,
        documentation,
        candidate=commit.candidate if commit is not None else None,
    )


def _run_worker_checks_after_names(
    args: argparse.Namespace,
    result_path: Path,
    quality_gate: bool,
    on_check: Callable[[str], None] | None = None,
    *,
    documentation: DocumentationCommitVerdict | None = None,
) -> tuple[dict[str, object], dict[str, object] | None]:
    """Record verified SwiftPM evidence without altering the ordinary gates."""
    ordered = getattr(args, "ordered_gate", None)
    if isinstance(ordered, OrderedGate):
        return _run_ordered_checks(args, on_check, documentation)
    filter_value = getattr(args, "test_filter", None)
    intent = getattr(args, "gate_test_intent", None)
    if not quality_gate or filter_value is not None:
        intent = None
    with pre_commit_test_reuse.worker_test_lane(
        Path(args.project_root).resolve(), intent, args.timeout
    ) as lane:
        result, markdown = _run_checks_with_markdown(args, quality_gate, filter_value)
        if pre_commit_test_reuse.did_reused_inputs_drift(lane):
            return _swift_inputs_drift_error(), markdown
        pre_commit_test_reuse.publish_test_evidence(
            lane, result_path.stem.rsplit("_", 1)[-1], result, markdown
        )
        return result, markdown


def _run_checks_with_markdown(
    args: argparse.Namespace, quality_gate: bool, filter_value: str | None
) -> tuple[dict[str, object], dict[str, object] | None]:
    """Stop on a blocking early lint, but keep the authoritative final lint."""
    blocker: dict[str, object] | None = None

    def check_markdown() -> bool:
        nonlocal blocker
        early = run_markdown_lint(args.project_root)
        if not markdown_preflight_passed(cast(JsonDict, early)):
            blocker = early
            return False
        return True

    token = swift_test_preflight.set(
        check_markdown if quality_gate and args.include_markdown_lint else None
    )
    selection = _swift_preflight_selection(quality_gate, filter_value)
    selection_token = swift_preflight_tests.set(selection)
    try:
        result = _run_worker_check_set(args, filter_value)
    finally:
        swift_preflight_tests.reset(selection_token)
        swift_test_preflight.reset(token)
    if selection is not None:
        result.update(selection.report())
    if blocker is not None:
        _report_markdown_blocker(result)
        return result, blocker
    markdown = (
        run_markdown_lint(args.project_root) if args.include_markdown_lint else None
    )
    return result, markdown


def _swift_preflight_selection(
    quality_gate: bool, test_filter: str | None
) -> SwiftPreflightTests | None:
    from cortex.tools.execution.pre_commit_final_worker_proof import challenge_id

    if (
        quality_gate
        and test_filter is None
        and not pre_commit_test_reuse.test_lane_active()
        and challenge_id() is None
    ):
        return SwiftPreflightTests()
    return None


def _run_worker_check_set(
    args: argparse.Namespace, test_filter: str | None
) -> dict[str, object]:
    return _run_checks(
        args.project_root,
        args.checks,
        args.timeout,
        args.coverage_threshold,
        args.strict,
        **({"test_filter": test_filter} if test_filter is not None else {}),
    )


def _report_markdown_blocker(result: dict[str, object]) -> None:
    failures = result.get("total_errors", 0)
    result.update(
        status=OperationStatus.ERROR.value,
        success=False,
        preflight_passed=False,
        total_errors=max(1, failures) if isinstance(failures, int) else 1,
        full_suite_validated=False,
        tests_not_run_reason="markdown_preflight_failed",
    )


def _swift_inputs_drift_error() -> dict[str, object]:
    return {
        "status": OperationStatus.ERROR.value,
        "success": False,
        "preflight_passed": False,
        "error": "SwiftPM test inputs changed during the final gate; run tests fresh.",
        "total_errors": 1,
    }


def main() -> None:
    """Entry point for detached worker."""
    from cortex.tools.execution.pre_commit_final_worker_proof import (
        final_worker_challenge,
        receive_worker_challenge,
    )

    args = _parse_worker_args()
    with (
        final_worker_challenge(receive_worker_challenge(), worker=True),
        worker_lease(Path(args.project_root)),
    ):
        worker_failed = _execute_worker(args)
    if worker_failed:
        sys.exit(1)


def _execute_worker(args: argparse.Namespace) -> bool:
    """Publish ordinary terminal errors before the workspace lease completes."""
    result_path = Path(args.result_file)
    pid = os.getpid()
    quality_gate = args.quality_gate
    # AI: Polling clients match the exact start time across atomic envelopes.
    started = time.time()
    write_status(result_path, "running", pid, quality_gate, started_at=started)
    try:
        _run_worker_once(args, result_path, started, pid, quality_gate)
    except Exception as e:
        logger.exception("Worker failed: %s", e)
        atomic_write(
            result_path,
            {
                "version": 1,
                "status": OperationStatus.ERROR.value,
                "started_at": started,
                "completed_at": time.time(),
                "pid": pid,
                "error": str(e),
                **(
                    {"retry_finalization": True}
                    if isinstance(e, OrderedCommitFinalizationError) and e.retry_allowed
                    else {}
                ),
                **({"quality_gate_pending": True} if quality_gate else {}),
            },
        )
        return True
    return False


if __name__ == "__main__":
    main()
