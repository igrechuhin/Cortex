"""Emit structured LogEvents from MCP tool results (additive; stderr + response fields)."""

from __future__ import annotations

import json
import logging
from typing import cast

from cortex.core.models import JsonValue, ModelDict
from cortex.core.phase_outcomes import PhaseStatus
from cortex.core.progress_types import PipelineProgress, QualityGateProgress
from cortex.tools.logging.logger import emit, format_for_agent
from cortex.tools.logging.models import LogEvent, LogLevel
from cortex.tools.logging.session_context import get_agent_log_context


def _event_context() -> tuple[str | None, str | None, str | None]:
    try:
        return get_agent_log_context()
    except Exception:
        return None, None, None


def _emit_optional(event: LogEvent) -> None:
    try:
        emit(event)
    except Exception:
        # AI: stderr can disappear after publication. Never retry the operation.
        logging.getLogger(__name__).debug("Diagnostic delivery failed")


def _check_label(result: ModelDict) -> str:
    # BELIEF: Only known check identifiers are safe to repeat outside the result.
    checks = result.get("checks")
    if isinstance(checks, list):
        for item in checks:
            if isinstance(item, dict) and item.get("status") in ("failed", "error"):
                name = item.get("name")
                if name in ("lint", "format", "tests", "quality", "type_check"):
                    return str(name)
    return "quality"


def quality_progress(result: ModelDict) -> QualityGateProgress:
    """Describe one gate response without copying check output or error strings."""
    # BELIEF: A pending job also carries preflight_passed=false.
    if result.get("status") == "running":
        outcome = PhaseStatus.RUNNING
        message = "Quality gate running"
    elif result.get("preflight_passed") is True:
        outcome = PhaseStatus.COMPLETED
        message = "Quality gate passed"
    else:
        outcome = PhaseStatus.FAILED
        message = "Quality gate failed"
    performed = result.get("checks_performed")
    count = len(performed) if isinstance(performed, list) else 0
    errors = result.get("total_errors")
    return QualityGateProgress(
        tool="quality_gate",
        phase="quality_gate",
        outcome=outcome,
        message=message,
        current_check=_check_label(result),
        checks_completed=count,
        checks_total=count,
        errors_found=errors if isinstance(errors, int) else 0,
    )


def build_quality_gate_log_events(
    result: ModelDict, progress: QualityGateProgress | None = None
) -> list[LogEvent]:
    """Adapt the same progress fields for the CLI and the agent table."""
    progress = progress or quality_progress(result)
    trace_id, requirement_id, commit_hash = _event_context()
    failed = progress.outcome == PhaseStatus.FAILED
    label = "passed" if progress.outcome == PhaseStatus.COMPLETED else progress.outcome
    return [
        LogEvent(
            event=f"quality_gate.{label}",
            level=LogLevel.ERROR if failed else LogLevel.INFO,
            component="run_quality_gate",
            trace_id=trace_id,
            requirement_id=requirement_id,
            commit_hash=commit_hash,
            message=progress.message,
            details={"check": progress.current_check} if failed else None,
            progress=progress,
        )
    ]


def append_agent_log_to_quality_result(
    result: ModelDict, progress: QualityGateProgress | None = None
) -> None:
    """Only failed checks receive an agent table. Pending jobs stay resumable."""
    progress = progress or quality_progress(result)
    events = build_quality_gate_log_events(result, progress)
    if progress.outcome == PhaseStatus.FAILED:
        result["agent_log"] = format_for_agent(events)
    for event in events:
        _emit_optional(event)


def _autofix_error_event(
    trace_id: str | None,
    requirement_id: str | None,
    commit_hash: str | None,
    component: str,
    parsed: ModelDict,
) -> list[LogEvent]:
    err = str(parsed.get("error", parsed.get("message", "autofix error")))
    return [
        LogEvent(
            event="autofix.error",
            level=LogLevel.ERROR,
            component=component,
            trace_id=trace_id,
            requirement_id=requirement_id,
            commit_hash=commit_hash,
            message=err[:500],
            details={"error": err[:300]},
        )
    ]


def _autofix_aggregate_fix_total(parsed: ModelDict) -> int:
    ef, wf, tf = (
        parsed.get("errors_fixed", 0),
        parsed.get("warnings_fixed", 0),
        parsed.get("type_errors_fixed", 0),
    )
    return sum(
        int(v)
        for v in (ef, wf, tf)
        if isinstance(v, int) or (isinstance(v, str) and v.isdigit())
    )


def _autofix_no_files_events(
    trace_id: str | None,
    requirement_id: str | None,
    commit_hash: str | None,
    component: str,
    parsed: ModelDict,
) -> list[LogEvent]:
    total = _autofix_aggregate_fix_total(parsed)
    msg = (
        "Autofix applied (no file paths reported)" if total > 0 else "Autofix completed"
    )
    details: dict[str, str | int | bool] = (
        {"fix_type": "aggregate", "fixes": total} if total > 0 else {"fix_type": "none"}
    )
    return [
        LogEvent(
            event="autofix.applied",
            level=LogLevel.INFO,
            component=component,
            trace_id=trace_id,
            requirement_id=requirement_id,
            commit_hash=commit_hash,
            message=msg,
            details=details,
        )
    ]


def _autofix_truncation_tail_event(
    trace_id: str | None,
    requirement_id: str | None,
    commit_hash: str | None,
    component: str,
    extra_count: int,
) -> LogEvent:
    return LogEvent(
        event="autofix.applied",
        level=LogLevel.INFO,
        component=component,
        trace_id=trace_id,
        requirement_id=requirement_id,
        commit_hash=commit_hash,
        message=f"{extra_count} additional files modified",
        details={"fix_type": "truncated", "extra": extra_count},
    )


def _autofix_per_file_events(
    trace_id: str | None,
    requirement_id: str | None,
    commit_hash: str | None,
    component: str,
    paths: list[str],
) -> list[LogEvent]:
    return [
        LogEvent(
            event="autofix.applied",
            level=LogLevel.INFO,
            component=component,
            trace_id=trace_id,
            requirement_id=requirement_id,
            commit_hash=commit_hash,
            message=f"Updated {path}",
            details={"file": path, "fix_type": "quality"},
        )
        for path in paths
    ]


def _autofix_files_events(
    trace_id: str | None,
    requirement_id: str | None,
    commit_hash: str | None,
    component: str,
    files: list[str],
) -> list[LogEvent]:
    max_files = 15
    head = files[:max_files]
    events = _autofix_per_file_events(
        trace_id, requirement_id, commit_hash, component, head
    )
    if len(files) > max_files:
        events.append(
            _autofix_truncation_tail_event(
                trace_id,
                requirement_id,
                commit_hash,
                component,
                len(files) - max_files,
            )
        )
    return events


def build_autofix_log_events(parsed: ModelDict) -> list[LogEvent]:
    """Build log events from parsed autofix JSON (success or tool error)."""
    trace_id, requirement_id, commit_hash = get_agent_log_context()
    component = "autofix"
    if str(parsed.get("status", "")).lower() == "error":
        return _autofix_error_event(
            trace_id, requirement_id, commit_hash, component, parsed
        )
    files_raw = parsed.get("files_modified")
    files = [str(x) for x in files_raw if str(x)] if isinstance(files_raw, list) else []
    if not files:
        return _autofix_no_files_events(
            trace_id, requirement_id, commit_hash, component, parsed
        )
    return _autofix_files_events(
        trace_id, requirement_id, commit_hash, component, files
    )


def append_agent_log_to_autofix_result(parsed: ModelDict) -> None:
    """Emit stderr events and set ``agent_log`` markdown on ``parsed``."""
    events = build_autofix_log_events(parsed)
    for ev in events:
        emit(ev)
    if events:
        parsed["agent_log"] = format_for_agent(events)


def _handoff_outcome(result: str, phase: str | None) -> PhaseStatus:
    try:
        # BELIEF: Successful state reads can return the manifest without a status.
        envelope = cast(JsonValue, json.loads(result))
    except (ValueError, RecursionError):
        return PhaseStatus.FAILED
    if not isinstance(envelope, dict):
        return PhaseStatus.FAILED
    # AI: A successful publication can carry a failed phase decision.
    state = envelope.get("pipeline_state")
    phases = state.get("phases") if isinstance(state, dict) else None
    decision = phases.get(phase) if isinstance(phases, dict) and phase else None
    status = decision.get("phase_status") if isinstance(decision, dict) else None
    if isinstance(status, str) and status in PhaseStatus:
        return PhaseStatus(status)
    if envelope.get("status") in (None, "ok", "success"):
        return PhaseStatus.COMPLETED
    return PhaseStatus.FAILED


def emit_pipeline_handoff_log(
    operation: str, pipeline: str, phase: str | None, result: str
) -> PipelineProgress | None:
    """Emit one structured line for handoff read/write/init/clear (legacy ops normalized)."""
    op = operation.lower().strip()
    if op in ("write_task", "write_result"):
        op = "write"
    elif op == "read_task":
        op = "read"
    elif op == "read_state":
        op = "read"
    if op not in ("write", "read", "init", "clear"):
        return None
    handoff_key = f"{pipeline}/{phase or ''}"
    progress = PipelineProgress(
        tool="pipeline",
        phase=phase or "handoff",
        pipeline=pipeline,
        operation=op,
        message=f"{op} {handoff_key}",
        outcome=_handoff_outcome(result, phase),
    )
    _emit_handoff_summary(progress, handoff_key, phase)
    return progress


def _emit_handoff_summary(
    progress: PipelineProgress, handoff_key: str, phase: str | None
) -> None:
    trace_id, requirement_id, commit_hash = _event_context()
    _emit_optional(
        LogEvent(
            event=f"pipeline_handoff.{progress.operation}",
            level=LogLevel.INFO,
            component="pipeline_handoff",
            trace_id=trace_id,
            requirement_id=requirement_id,
            commit_hash=commit_hash,
            message=progress.message,
            progress=progress,
            details={
                "pipeline": progress.pipeline,
                "phase": phase or "",
                "handoff_key": handoff_key,
            },
        )
    )
