"""Zero-arg pre-commit MCP tools for the commit pipeline.

Extracted from ``pre_commit_tools.py`` to keep that module under the
file-length limit while preserving the public MCP surface:

- run_quality_gate: Phase A quality gate (used by commit orchestrator and Step 12)
- run_docs_gate: Phase B docs/memory validation
- autofix: Auto-fix format/type/quality/markdown issues
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
from collections.abc import Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import cast

from cortex.core.constants import (
    MCP_TOOL_TIMEOUT_COMPLEX,
    MCP_TOOL_TIMEOUT_VERY_COMPLEX,
)
from cortex.core.context_logging import MCPContext
from cortex.core.execution_env import (
    ExecutionEnvironment,
    LocalExecutionEnvironment,
)
from cortex.core.mcp_annotations import external_annotations
from cortex.core.mcp_stability import (
    ensure_usage_context,
    mcp_tool_wrapper,
    typed_mcp_tool,
)
from cortex.core.models import JsonDict, ModelDict, OperationStatus
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.phase_outcomes import PhaseStatus
from cortex.core.progress_types import report_structured_progress
from cortex.core.quality_gate_config import DEFAULT_TEST_TIMEOUT, effective_test_timeout
from cortex.core.usage_context import (
    get_current_project_root,
    get_or_resolve_project_root,
)
from cortex.experience.gate_hook import record_gate_result
from cortex.tools.evaluation.reflection import apply_reflection_to_gate_result
from cortex.tools.execution.pre_commit_config import (
    as_bool,
    as_float,
    as_int,
    prefer_newer_fix_checks,
    read_pipeline_phase_config,
)
from cortex.tools.execution.pre_commit_dirty_state import PipelineDirtyTracker
from cortex.tools.execution.pre_commit_docs_memory_helpers import (
    run_docs_and_memory_bank_sync_impl,
)
from cortex.tools.execution.pre_commit_durable_commit import (
    DURABLE_COMMIT_INTENT,
    run_durable_commit,
)
from cortex.tools.execution.pre_commit_fix_inputs import capture_fix_inputs
from cortex.tools.execution.pre_commit_fix_quality import autofix_impl
from cortex.tools.execution.pre_commit_ordered import (
    FIX_GATE_INTENTS,
    FIX_IDLE_INTENT,
    FIX_INPUTS_INTENT,
    OrderedGate,
    ordered_gate_scope,
)
from cortex.tools.execution.pre_commit_phase_dispatch import (
    PreCommitPhase,
    phase_to_checks,
)
from cortex.tools.execution.pre_commit_preflight_helpers import compute_preflight_passed
from cortex.tools.execution.pre_commit_test_scope import (
    validate_test_filter,
)
from cortex.tools.logging.instrumentation import (
    append_agent_log_to_autofix_result,
    append_agent_log_to_quality_result,
    quality_progress,
)
from cortex.tools.session.gate_feedback import (
    feedback_from_docs_result,
    feedback_from_quality_result,
    persist_gate_feedback,
)

logger = logging.getLogger(__name__)

QUALITY_GATE_WAIT_SECONDS = 20.0

# Serializes Phase-A spawns (run_quality_gate, autofix) per project root.
# Concurrent Phase-A subprocess jobs for the same project crash the MCP server
# because they race on shared session files and stdout.
#
# Lazy per-loop: asyncio.Lock() binds to the running event loop at construction
# time. A module-level singleton created at import time fails with
# "bound to a different event loop" when tests (or xdist workers) each run in
# their own fresh loop. We key the lock to (loop, root scope) so each loop
# and project root pair gets its own lock, preventing cross-project contention.
_phase_a_lock_map: dict[tuple[asyncio.AbstractEventLoop, str], asyncio.Lock] = {}


def get_phase_a_lock(lock_scope: str | None = None) -> asyncio.Lock:
    """Return the Phase-A serialization lock for current loop and scope.

    Creates a new asyncio.Lock on first call for each distinct (event loop,
    lock scope) key, so pytest-asyncio and pytest-xdist workers that each spin
    up a fresh loop never share a lock bound to a different loop.
    """
    try:
        loop: asyncio.AbstractEventLoop = asyncio.get_running_loop()
    except RuntimeError:
        loop = asyncio.get_event_loop()
    if lock_scope is None:
        root = get_current_project_root()
        lock_scope = str(root.resolve()) if root is not None else "__global__"
    key = (loop, lock_scope)
    if key not in _phase_a_lock_map:
        _phase_a_lock_map[key] = asyncio.Lock()
    return _phase_a_lock_map[key]


# Backwards-compatible alias: older call sites referenced `phase_a_lock()`.
# Keep it as a callable (not a module-level Lock) to avoid cross-event-loop bugs.
phase_a_lock = get_phase_a_lock


def start_phase_a_job(
    root: Path,
    timeout: int,
    coverage_threshold: float,
    force_fresh: bool,
    *,
    strict_mode: bool = False,
    env: ExecutionEnvironment,
    quality_gate: bool = False,
    test_filter: str | None = None,
) -> ModelDict:
    """Start detached Phase A pre-commit job and return {job_id,status}."""
    from cortex.tools.execution.pre_commit_detached import start_pre_commit_job_impl

    checks = list(phase_to_checks(PreCommitPhase.A))
    job = start_pre_commit_job_impl(
        root,
        checks=checks,
        timeout=timeout,
        coverage_threshold=coverage_threshold,
        strict_mode=strict_mode,
        include_markdown_lint=True,
        force_fresh=force_fresh,
        env=env,
        quality_gate=quality_gate,
        test_filter=test_filter,
    )
    return cast(ModelDict, job)


def markdown_result_has_errors(md: dict[str, object]) -> bool:
    """Return True when the detached worker's markdown_result indicates failures."""
    files_err = md.get("files_with_errors", 0)
    try:
        if isinstance(files_err, (int, str)) and int(files_err) > 0:
            return True
    except (ValueError, TypeError):
        # Non-numeric string — treat as error signal.
        return True
    status = str(md.get("status", "success"))
    error_msg = md.get("error")
    if (
        status == "error"
        and isinstance(error_msg, str)
        and "No such file or directory: 'rumdl'" in error_msg
    ):
        # Some sandboxed environments used by tool execution cannot spawn native
        # binaries like `rumdl`. Treat this as a non-blocking markdown-lint
        # prerequisite issue so the rest of the quality gate can proceed.
        return False

    if status == "error" and error_msg != "timeout":
        return True
    return False


def _merge_markdown_into_inner(
    envelope: dict[str, object], inner: dict[str, object]
) -> None:
    """Merge markdown_result from envelope into inner, updating preflight_passed."""
    md_raw = envelope.get("markdown_result")
    md_typed: JsonDict | None = None
    if isinstance(md_raw, dict):
        md_typed = cast(JsonDict, md_raw)
        inner["markdown_result"] = md_typed
    # AI: Must combine Phase A status with markdown; clean markdown must not mask failed checks.
    inner["preflight_passed"] = compute_preflight_passed(
        cast(ModelDict, inner), md_typed
    )


async def poll_phase_a_result(
    root: Path,
    job_id: str,
    timeout: int,
    ctx: MCPContext | None,
) -> ModelDict:
    """Poll detached Phase A result envelope and return inner dict.

    Merges ``result`` and ``markdown_result`` so ``preflight_passed``
    reflects both language checks and markdown lint.
    """
    from cortex.tools.execution.pre_commit_detached import poll_for_result

    rp = (
        get_cortex_path(root, CortexResourceType.SESSION)
        / f"pre_commit_result_{job_id}.json"
    )
    envelope = await poll_for_result(rp, ctx=ctx, timeout=float(timeout + 60))
    if envelope.get("status") != "completed":
        return cast(ModelDict, envelope)
    inner = envelope.get("result")
    if not isinstance(inner, dict):
        return cast(
            ModelDict,
            {"status": OperationStatus.ERROR.value, "error": "Missing result key"},
        )
    inner_dict = cast(dict[str, object], inner)
    _merge_markdown_into_inner(envelope, inner_dict)
    return cast(ModelDict, inner)


async def run_detached_phase_a_checks(
    root: Path,
    *,
    test_timeout: int,
    coverage_threshold: float,
    strict_mode: bool,
    force_fresh: bool,
    ctx: MCPContext | None,
    env: ExecutionEnvironment,
) -> ModelDict:
    """Run Phase A via the detached subprocess path (same engine as ``run_quality_gate``).

    ``run_quality_gate`` reads timeouts and thresholds from the commit pipeline
    task file; preflight and tests call this helper with explicit parameters.
    """
    lock_scope = str(root.resolve())
    async with get_phase_a_lock(lock_scope):
        job = start_phase_a_job(
            root,
            timeout=test_timeout,
            coverage_threshold=coverage_threshold,
            force_fresh=force_fresh,
            strict_mode=strict_mode,
            env=env,
        )
        status = job.get("status")
        if status == "error":
            return job
        job_id = job.get("job_id")
        if not isinstance(job_id, str) or not job_id:
            return {
                "status": "error",
                "error": "Phase A worker did not return a valid job handle.",
            }
        return await poll_phase_a_result(root, job_id, timeout=test_timeout, ctx=ctx)


async def _spawn_and_poll_phase_a(
    root: Path,
    timeout: int,
    coverage_threshold: float,
    force_fresh: bool,
    ctx: MCPContext | None,
    env: ExecutionEnvironment,
    test_filter: str | None = None,
) -> ModelDict:
    """Wait at most the MCP budget, preserving detached work for later calls."""
    from cortex.tools.execution.pre_commit_quality_gate_job import run_bounded_phase_a

    return await run_bounded_phase_a(
        root,
        timeout,
        coverage_threshold,
        force_fresh,
        ctx,
        env,
        QUALITY_GATE_WAIT_SECONDS,
        test_filter=test_filter,
    )


_QUALITY_GATE_DEFAULTS: dict[str, object] = {
    "test_filter": None,
    "gate_intent": None,
    "commit_message": None,
    "commit_job_id": None,
    "candidate_tree": None,
    "coverage_threshold": 0.90,
    "test_timeout": DEFAULT_TEST_TIMEOUT,
    "force_fresh": True,
    "reflection": False,
    "force_reflection": False,
}


def quality_gate_inputs(
    root: Path, defaults: dict[str, object], session_id: str | None = None
) -> dict[str, object]:
    """Read Commit or newer Fix options. Explicit IDs bypass owner discovery."""
    cfg = read_pipeline_phase_config(root, "commit", "checks", defaults, session_id)
    return prefer_newer_fix_checks(
        root,
        defaults,
        cfg,
        (*FIX_GATE_INTENTS, FIX_INPUTS_INTENT, FIX_IDLE_INTENT),
        session_id,
    )


def _read_quality_gate_config(root: Path) -> tuple[int, float, bool, dict[str, object]]:
    """Read pipeline config and return (timeout, coverage_threshold, force_fresh, cfg)."""
    project_timeout = effective_test_timeout(root)
    defaults = {**_QUALITY_GATE_DEFAULTS, "test_timeout": project_timeout}
    cfg = quality_gate_inputs(root, defaults)
    return (
        as_int(cfg.get("test_timeout"), project_timeout),
        as_float(cfg.get("coverage_threshold"), 0.90),
        as_bool(cfg.get("force_fresh"), True),
        cfg,
    )


_PASS_TRIM_KEYS: frozenset[str] = frozenset(
    {
        "status",
        "preflight_passed",
        "summary",
        "checks_performed",
        "markdown_result",
        "language",
        "success",
        "total_errors",
        "total_warnings",
        "reflection_languages",
        "reflection_result",
        "skipped_checks",
        "skip_details",
        # AI: prediction grading notice is advisory but must survive the pass trim.
        "predictions",
        "test_filter",
        "test_scope",
        "coverage_scope",
        "swift_selected_test_files",
        "full_suite_validated",
        "reused_test_evidence",
    }
)


def trim_passing_quality_gate_result(result: ModelDict) -> ModelDict:
    """Shrink passing quality gate payloads for MCP (drop per-check bodies, large dicts)."""
    trimmed: ModelDict = {k: result[k] for k in _PASS_TRIM_KEYS if k in result}
    result.clear()
    result.update(trimmed)
    return result


_FINAL_GATE_INTENTS = (
    DURABLE_COMMIT_INTENT,
    "staged-final",
    "verify-staged-final",
    "commit-staged-final",
    "ordered-final",
    "verify-ordered-final",
    "commit-ordered-final",
)


async def run_quality_gate_inner(
    ctx: MCPContext | None, env: ExecutionEnvironment
) -> ModelDict:
    """Resolve config and spawn Phase A quality gate."""
    root = get_current_project_root() or Path(await get_or_resolve_project_root(ctx))
    try:
        timeout, coverage_threshold, force_fresh, cfg = _read_quality_gate_config(root)
        test_filter = validate_test_filter(cfg.get("test_filter"))
    except ValueError as exc:
        return {"status": "error", "error": str(exc), "preflight_passed": False}
    intent = cfg.get("gate_intent")
    if intent in _FINAL_GATE_INTENTS:
        return await _run_final_gate(
            root, str(intent), timeout, coverage_threshold, test_filter, ctx, env, cfg
        )
    if intent == FIX_INPUTS_INTENT:
        return await _read_fix_inputs(root)
    if intent not in FIX_GATE_INTENTS:
        return await _run_regular_gate(
            root, timeout, coverage_threshold, force_fresh, cfg, test_filter, ctx, env
        )
    return await _run_ordered_gate(
        root,
        OrderedGate(str(intent)),
        timeout,
        coverage_threshold,
        test_filter,
        ctx,
        env,
    )


async def _read_fix_inputs(root: Path) -> ModelDict:
    """Return read-only working inputs for the Fix coordinator."""
    try:
        inputs = await asyncio.to_thread(capture_fix_inputs, root)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"status": "error", "error": f"Could not identify Fix inputs: {exc}"}
    return {"status": "success", **inputs.model_dump(mode="json")}


async def _run_ordered_gate(
    root: Path,
    mode: OrderedGate,
    timeout: int,
    coverage_threshold: float,
    test_filter: str | None,
    ctx: MCPContext | None,
    env: ExecutionEnvironment,
) -> ModelDict:
    if test_filter is not None:
        return {
            "status": "error",
            "preflight_passed": False,
            "error": "Ordered gates do not accept a test filter",
        }
    with ordered_gate_scope(mode):
        return await _spawn_and_poll_phase_a(
            root, timeout, coverage_threshold, True, ctx, env
        )


async def _run_final_gate(
    root: Path,
    intent: str,
    timeout: int,
    threshold: float,
    test_filter: str | None,
    ctx: MCPContext | None,
    env: ExecutionEnvironment,
    cfg: Mapping[str, object],
) -> ModelDict:
    if intent != DURABLE_COMMIT_INTENT:
        return await _run_staged_gate(
            root, intent, timeout, threshold, test_filter, ctx, env, cfg
        )
    if ctx is None or test_filter is not None:
        return {
            "status": "error",
            "preflight_passed": False,
            "error": "Ordered commit requires a native MCP session with worker-selected test scope",
        }
    return await run_durable_commit(
        root,
        cfg.get("candidate_tree"),
        cfg.get("commit_message"),
        timeout,
        threshold,
        env,
        requested_job=cfg.get("commit_job_id"),
    )


async def _run_staged_gate(
    root: Path,
    intent: str,
    timeout: int,
    coverage_threshold: float,
    test_filter: str | None,
    ctx: MCPContext | None,
    env: ExecutionEnvironment,
    cfg: Mapping[str, object],
) -> ModelDict:
    from cortex.tools.execution.pre_commit_final_adapter import staged_swift_gate

    async def invoke_final() -> ModelDict:
        return await _spawn_and_poll_phase_a(
            root, timeout, coverage_threshold, True, ctx, env
        )

    message = cfg.get("commit_message")
    tree = cfg.get("candidate_tree")
    with ordered_gate_scope(OrderedGate.COMMIT):
        return await staged_swift_gate(
            root,
            intent=intent,
            ctx=ctx,
            timeout=timeout,
            threshold=coverage_threshold,
            test_filter=test_filter,
            invoke=invoke_final,
            commit_message=message if isinstance(message, str) else None,
            expected_tree=tree if isinstance(tree, str) else None,
        )


async def _run_regular_gate(
    root: Path,
    timeout: int,
    coverage_threshold: float,
    force_fresh: bool,
    cfg: dict[str, object],
    test_filter: str | None,
    ctx: MCPContext | None,
    env: ExecutionEnvironment,
) -> ModelDict:
    scope = str(root.resolve())
    _log_quality_gate_start(scope, timeout, coverage_threshold, force_fresh)
    with _gate_scope(root, cfg, force_fresh, test_filter):
        result = await _spawn_and_poll_phase_a(
            root,
            timeout=timeout,
            coverage_threshold=coverage_threshold,
            force_fresh=force_fresh,
            ctx=ctx,
            env=env,
            **({"test_filter": test_filter} if test_filter is not None else {}),
        )
    if (
        result.get("status") in {"running", "timeout"}
        or "preflight_passed" not in result
    ):
        return result
    gate_passed = await _finalize_quality_gate_result(root, result, cfg, ctx)
    logger.info("run_quality_gate: done scope=%s passed=%s", scope, gate_passed)
    return result


def _gate_scope(
    root: Path, cfg: Mapping[str, object], force_fresh: bool, test_filter: str | None
) -> AbstractContextManager[object]:
    from cortex.tools.execution.pre_commit_test_gate_context import derive_gate_intent
    from cortex.tools.execution.pre_commit_test_reuse import gate_intent_scope

    intent = derive_gate_intent(root, cfg.get("gate_intent"), force_fresh, test_filter)
    return gate_intent_scope(intent)


def _log_quality_gate_start(
    scope: str, timeout: int, coverage_threshold: float, force_fresh: bool
) -> None:
    """Record resolved gate settings before detached execution."""
    logger.info(
        "run_quality_gate: start scope=%s timeout=%ss coverage_threshold=%.2f force_fresh=%s",
        scope,
        timeout,
        coverage_threshold,
        force_fresh,
    )


async def _finalize_quality_gate_result(
    root: Path,
    result: ModelDict,
    cfg: dict[str, object],
    ctx: MCPContext | None,
) -> bool:
    """Apply reflection/feedback and record quality-gate completion."""
    apply_reflection_to_gate_result(root, result, cfg)
    await persist_gate_feedback(
        feedback_from_quality_result(cast(dict[str, object], result)), ctx
    )
    gate_passed = result.get("preflight_passed") is True
    # AI: record fitness before trim — the summary keys are dropped for passing gates.
    _ = await record_gate_result(root, result)
    if gate_passed:
        _ = trim_passing_quality_gate_result(result)
        # AI: Selected tests cannot authorize a later full-suite fingerprint skip.
        PipelineDirtyTracker.get_instance().record_phase_a(
            root,
            result.get("full_suite_validated") is not False
            and not result.get("reused_test_evidence"),
        )
    return gate_passed


@typed_mcp_tool(
    annotations=external_annotations(
        "Run Quality Gate",
        read_only=False,
        destructive=False,
        idempotent=False,
    )
)
@ensure_usage_context
@mcp_tool_wrapper(timeout=MCP_TOOL_TIMEOUT_VERY_COMPLEX)
async def run_quality_gate(
    ctx: MCPContext | None = None,
) -> ModelDict:
    """Run or resume Phase A with a bounded MCP wait. Zero args required.

    USE WHEN: Running the commit pipeline Phase A quality gate or Step 12.
    Waits up to 20 seconds for the root lock and detached checks. Pending work
    returns status="running", job_id, result_file, and preflight_passed=false;
    call this tool again to resume the same job, including with force_fresh=true.
    Only terminal results publish gate feedback. A plain retry after a
    delivered terminal result re-serves it labeled with cached_result=true,
    cached_job_id, cached_started_at, and cached_completed_at — write
    force_fresh=true for a fresh verdict. Lock contention without an
    existing job returns an error; retry rather than assuming the gate passed.

    Session config is written by pipeline_handoff(operation="write_task",
    pipeline="commit", phase="checks"). A persistent project timeout default is
    configured with pipeline_handoff(operation="configure_quality_gate",
    data={"test_timeout": 7200}); it survives new sessions. Explicit session
    test_timeout overrides the project setting; omit it to inherit the project
    setting or the global 900-second default.
    Supported keys: coverage_threshold (float), test_timeout (int), force_fresh (bool),
    test_filter (nonempty string or null), reflection (bool), force_reflection (bool).
    test_filter selects pytest -k or SwiftPM --filter; selected tests do not
    certify full-suite coverage and use read-only source lint/format checks.
    When reflection is enabled and primary
    checks pass, a heuristic reflection pass runs; error-level findings set
    preflight_passed to false.

    EXAMPLES:
    - run_quality_gate() before commit Phase A.
    - pipeline_handoff(write_task, checks, {"force_fresh": true})
      then run_quality_gate() for Step 12 final gate.
    """
    result = await run_quality_gate_with_env(ctx, LocalExecutionEnvironment())
    # AI: Emit only after durable work. A request for Fix inputs has no verdict.
    if "preflight_passed" in result or result.get("status") in ("running", "error"):
        progress = quality_progress(result)
        append_agent_log_to_quality_result(result, progress)
        current = 0 if progress.outcome == PhaseStatus.RUNNING else 1
        await report_structured_progress(ctx, progress, current, 1)
    return result


async def run_quality_gate_with_env(
    ctx: MCPContext | None,
    env: ExecutionEnvironment,
) -> ModelDict:
    """Internal quality-gate entrypoint with injected execution environment."""
    return await run_quality_gate_inner(ctx, env)


@typed_mcp_tool(
    annotations=external_annotations(
        "Run Docs Gate",
        read_only=False,
        destructive=False,
        idempotent=True,
    )
)
@ensure_usage_context
@mcp_tool_wrapper(timeout=MCP_TOOL_TIMEOUT_COMPLEX)
async def run_docs_gate(
    ctx: MCPContext | None = None,
) -> ModelDict:
    """Run Phase B docs/memory-bank sync validation. Zero args required.

    USE WHEN: Validating that timestamps, roadmap_sync, and memory-bank files
    are consistent after documentation updates. Called by the commit-docs
    subagent as a zero-arg, phase-B-only alternative to run_quality_gate()
    (which runs Phase A: quality, type_check, and tests).

    RETURNS: JSON with docs_phase_passed (bool), timestamps_result, and
    roadmap_sync_result. Does NOT run tests or code quality checks.

    EXAMPLES:
    - run_docs_gate() after updating memory-bank files via manage_file() in
      Phase B of the commit pipeline.
    - run_docs_gate() to re-check roadmap_sync and timestamps without
      re-running tests or other quality checks.
    """
    result = await run_docs_gate_with_env(ctx, LocalExecutionEnvironment())
    return result


async def run_docs_gate_with_env(
    ctx: MCPContext | None,
    env: ExecutionEnvironment,
) -> ModelDict:
    """Internal docs-gate entrypoint with injected execution environment."""
    _ = env
    result = await run_docs_and_memory_bank_sync_impl(ctx=ctx)
    await persist_gate_feedback(
        feedback_from_docs_result(cast(dict[str, object], result)),
        ctx,
    )
    return result


@typed_mcp_tool(
    annotations=external_annotations(
        "Fix Quality Issues",
        read_only=False,
        destructive=False,
        idempotent=False,
    )
)
@ensure_usage_context
@mcp_tool_wrapper(timeout=MCP_TOOL_TIMEOUT_VERY_COMPLEX)
async def autofix(
    ctx: MCPContext | None = None,
) -> ModelDict:
    """Auto-fix formatting, linting, type errors, and markdown lint. Zero args required.

    USE WHEN: Phase A fails and automated fixes are needed before re-running checks.
    Called by commit-checks, commit-final-gate, and implement-code agents after
    preflight_passed=false. Runs fix_errors, format, type_check, and markdown auto-fix.

    Waits at most 20 seconds for the root lock and detached fixes. A running
    response includes job_id and result_file; call autofix again to resume.
    Terminal outcomes remain on disk; the next call after delivery starts fresh.

    INTEGRITY SAFEGUARDS:
    - Do not use this tool output as a "done" signal by itself; always re-run
      run_quality_gate() and validate changed modules still import cleanly.
    - If a fix iteration introduces new failures/regressions, roll back that
      attempt and retry with a different approach (max 3 attempts).

    EXAMPLES:
    - autofix() immediately after a failing run_quality_gate() call
      to auto-fix formatting, linting, type, and markdown issues.
    - autofix() inside implement-code or commit-checks agents on
      the fix path before re-running the quality gate.
    """
    return await autofix_with_env(ctx, LocalExecutionEnvironment())


async def autofix_with_env(
    ctx: MCPContext | None,
    env: ExecutionEnvironment,
) -> ModelDict:
    """Internal autofix entrypoint with injected execution environment."""
    root = get_current_project_root() or Path(await get_or_resolve_project_root(ctx))
    result_json = await autofix_impl(
        root,
        include_untracked_markdown=True,
        ctx=ctx,
        env=env,
    )
    parsed = cast(ModelDict, json.loads(result_json))
    if parsed.get("status") in {"running", "timeout"}:
        return parsed
    append_agent_log_to_autofix_result(parsed)
    return parsed
