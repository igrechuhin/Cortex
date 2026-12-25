"""Filesystem read/write operations for pipeline_handoff session state."""

from __future__ import annotations

import json
import logging
import shutil
import sqlite3
from pathlib import Path
from typing import cast

from pydantic import BaseModel, Field

from cortex.core.file_snapshot import FileStateCache
from cortex.core.models import OperationStatus
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.phase_outcomes import PhaseStatus as PhaseStatus
from cortex.core.phase_outcomes import phase_outcome
from cortex.experience.workflow_attempt import Worker

from .phase_contracts import validate_result, validate_task
from .phase_result_receipt import PhaseResultReceipt
from .phase_result_status import PhaseResultStatus
from .phase_result_verification import PhaseResultVerification
from .pipeline_handoff_clock import PIPELINE_TTL_SECONDS, age_seconds, now_iso
from .pipeline_handoff_lock import (
    PipelineClaimLockTimeout,
    pipeline_claim_lock,
    pipeline_state_lock,
)
from .pipeline_handoff_session import get_session_id

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Path helpers
# ---------------------------------------------------------------------------


def pipeline_dir(
    project_root: Path, pipeline: str, *, prefer_run_id: str | None = None
) -> Path:
    """Return .cortex/.session/{session_id}/{pipeline}/.

    # AI: resolution is pipeline-scoped so adoption can never latch a run
    # of another pipeline (e.g. resume(implement) grabbing a fresher dead
    # quality run); prefer_run_id threads init's explicit resume override
    # through the same guarded resolution.
    """
    session_id = get_session_id(
        project_root, pipeline=pipeline, prefer_run_id=prefer_run_id
    )
    base = get_cortex_path(project_root, CortexResourceType.SESSION)
    return base / session_id / pipeline


def get_file_state_cache(session_id: str, project_root: Path) -> FileStateCache:
    """Create a session-scoped file state cache instance."""
    base = get_cortex_path(project_root, CortexResourceType.SESSION)
    return FileStateCache(base / session_id)


def task_path(pipeline_dir: Path, phase: str) -> Path:
    return pipeline_dir / f"{phase}-task.json"


def result_path(pipeline_dir: Path, phase: str) -> Path:
    return pipeline_dir / f"{phase}-result.json"


def state_path(pipeline_dir: Path) -> Path:
    return pipeline_dir / "pipeline.json"


def event_log_path(pipeline_dir: Path) -> Path:
    return pipeline_dir / "pipeline.log"


class EventLogEntry(BaseModel):
    """Single append-only event log record."""

    phase: str = Field(min_length=1)
    timestamp: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    data_keys: list[str] = Field(default_factory=list)
    status: PhaseStatus | None = None
    receipt: PhaseResultReceipt | None = None


# ---------------------------------------------------------------------------
# Operations
# ---------------------------------------------------------------------------


def _is_pipeline_stale(state_file: Path) -> bool:
    """Return True if pipeline.json is older than PIPELINE_TTL_SECONDS."""
    if not state_file.exists():
        return False
    try:
        data: object = json.loads(state_file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return True
        started_raw = cast(dict[str, object], data).get("started_at")
        if not isinstance(started_raw, str):
            return True
        return age_seconds(started_raw) > PIPELINE_TTL_SECONDS
    except (OSError, json.JSONDecodeError, ValueError):
        return True


def _parse_init_data(data: str) -> dict[str, object]:
    try:
        parsed: object = json.loads(data)
        if isinstance(parsed, dict):
            return cast(dict[str, object], parsed)
        return {"raw": data}
    except json.JSONDecodeError:
        return {"raw": data}


def op_init(project_root: Path, pipeline: str, data: str | None) -> str:
    """Create the pipeline directory and ensure the manifest exists.

    # AI: init must be idempotent against a live pipeline. A second init
    # call (whether an intentional restart, a retried tool call, or a
    # zero-arg call that resolved stale routing from a leftover
    # current-task.json "operation":"init") previously rebuilt the state
    # dict from scratch every time, always resetting phases to {} and
    # started_at to now — silently discarding every phase already written
    # in the same run (the observed "only the latest phase survives, with
    # started_at jumped forward" bug). Only a genuinely stale or missing
    # pipeline.json gets a fresh phases={} state; an existing, non-stale
    # manifest is loaded and preserved, with any init `data` merged on top.
    """
    extra = _parse_init_data(data) if data else {}
    # AI: resume_run_id is an explicit resume override for identity
    # resolution, not pipeline state — extract it before the manifest
    # merge so it never pollutes pipeline.json.
    if {
        "phases",
        "session_id",
        "pipeline",
        "started_at",
        "workflow_run_id",
    } & extra.keys():
        return json.dumps({"status": "error", "error": "Reserved pipeline state"})
    resume_run_id = extra.pop("resume_run_id", None)
    prefer = resume_run_id if isinstance(resume_run_id, str) and resume_run_id else None
    pdir = pipeline_dir(project_root, pipeline, prefer_run_id=prefer)
    return _prepare_pipeline(project_root, pdir, pipeline, extra)


def _prepare_pipeline(
    project_root: Path, pdir: Path, pipeline: str, extra: dict[str, object]
) -> str:
    state_file = state_path(pdir)
    if state_file.exists() and _is_pipeline_stale(state_file):
        ttl_hours = PIPELINE_TTL_SECONDS // 3600
        logger.warning(
            "pipeline_handoff: stale '%s' pipeline state detected (>%dh); clearing.",
            pipeline,
            ttl_hours,
        )
        # AI: close the stale run's window in the store so it is never
        # offered for resume after its handoff files are wiped.
        _record_run_end_best_effort(project_root, pipeline, "abandoned")
        shutil.rmtree(pdir, ignore_errors=True)
    pdir.mkdir(parents=True, exist_ok=True)
    # AI: lock + atomic replace close the same race this whole fix targets:
    # a concurrent _update_pipeline_state_file read-modify-write on this
    # same file must never interleave with this one (lock), and no reader
    # may ever observe a partially-written manifest (atomic replace).
    try:
        with pipeline_state_lock(state_file):
            state = load_or_create_state(state_file, pipeline, project_root)
            _initialize_run(project_root, pdir, state, extra.pop("workflow", None))
            state.update(extra)
            atomic_write_json(state_file, state)
    except (OSError, ValueError) as exc:
        return json.dumps({"status": "error", "error": str(exc)})
    return json.dumps(
        {
            "status": "ok",
            "pipeline_dir": str(pdir),
            "run_id": state.get("workflow_run_id"),
            "session_id": get_session_id(project_root, pipeline=pipeline),
        },
        indent=2,
    )


def _initialize_run(
    root: Path, directory: Path, state: dict[str, object], options: object
) -> None:
    from cortex.experience.workflow_history import initialize_run

    # AI: never bootstrap a legacy projection with today's workflow identity.
    if state_path(directory).exists() and options is None:
        return
    run_id = initialize_run(root, directory, state, options)
    if run_id is not None:
        state["workflow_run_id"] = run_id


def op_write_task(
    project_root: Path, pipeline: str, phase: str, data: str | None
) -> str:
    """Write task data for a subagent. Called by orchestrator before invoking a phase."""
    fields = parse_result_data(data)
    try:
        validate_task(pipeline, phase, fields)
    except ValueError as exc:
        return json.dumps({"status": "error", "error": str(exc)})
    pdir = pipeline_dir(project_root, pipeline)
    pdir.mkdir(parents=True, exist_ok=True)
    payload: dict[str, object] = {**fields, "phase": phase, "written_at": now_iso()}
    tfile = task_path(pdir, phase)
    with pipeline_state_lock(tfile):
        atomic_write_json(tfile, payload)
    return json.dumps(
        {"status": "ok", "task_file": str(tfile), "phase": phase}, indent=2
    )


def _load_pipeline_state_fallback(state_file: Path) -> object:
    if not state_file.exists():
        return {}
    try:
        return json.loads(state_file.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def op_read_task(project_root: Path, pipeline: str, phase: str) -> str:
    """Read the task file for a phase. First thing a subagent calls.

    When no explicit task file exists (orchestrator skipped write_task), falls back
    to returning the cumulative pipeline state so the subagent still has context
    from prior phases.  The response includes ``status="not_found"`` so the subagent
    knows it is working from state rather than an explicit task.
    """
    pdir = pipeline_dir(project_root, pipeline)
    tfile = task_path(pdir, phase)
    if tfile.exists():
        try:
            return tfile.read_text(encoding="utf-8")
        except OSError as e:
            return json.dumps(
                {"status": OperationStatus.ERROR.value, "error": str(e)}, indent=2
            )
    sfile = state_path(pdir)
    prior_state = _load_pipeline_state_fallback(sfile)
    return json.dumps(
        {
            "status": "not_found",
            "phase": phase,
            "pipeline": pipeline,
            "message": (
                f"No explicit task written for phase '{phase}'. "
                "Using pipeline state as context — orchestrator skipped write."
            ),
            "pipeline_state": prior_state,
        },
        indent=2,
    )


def load_or_create_state(
    state_file: Path, pipeline: str, project_root: Path
) -> dict[str, object]:
    """Load pipeline state from file or return fresh state dict."""
    if state_file.exists():
        try:
            loaded = json.loads(state_file.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                loaded_typed: dict[str, object] = cast(dict[str, object], loaded)
                return {
                    str(k): v for k, v in loaded_typed.items()
                }  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
        except (OSError, json.JSONDecodeError):
            pass
    return {
        "session_id": get_session_id(project_root, pipeline=pipeline),
        "pipeline": pipeline,
        "started_at": now_iso(),
        "phases": {},
    }


_ROUTING_KEYS: frozenset[str] = frozenset({"operation", "phase", "pipeline"})

# Keys that carry pipeline config/hints rather than phase result data.
# When present in a write_result payload these are lifted to a top-level
# "config" block so they do not pollute the phase result record.
PHASE_CONFIG_KEYS: frozenset[str] = frozenset(
    {
        "force_fresh",
        "test_timeout",
        "test_filter",
        "gate_intent",
        "coverage_threshold",
        "reflection",
        "force_reflection",
    }
)


# AI: Record final-gate intent when the orchestrator requests fresh checks
# at that frontier, leaving the completed Phase A result intact.
def op_write_commit_checks_config(project_root: Path, data: str | None) -> str | None:
    """Save a standard commit's config-only checks write as a task."""
    options = parse_result_data(data)
    if not options or not PHASE_CONFIG_KEYS.issuperset(options):
        return None
    if options.get("force_fresh") is True and "gate_intent" not in options:
        from cortex.tools.execution.pre_commit_test_gate_context import (
            GateUse,
            standard_commit_frontier,
        )

        if standard_commit_frontier(project_root) is GateUse.FINAL:
            options["gate_intent"] = GateUse.FINAL.value
    return op_write_task(project_root, "commit", "checks", json.dumps(options))


def extract_routing_keys(
    data: str | None,
) -> tuple[dict[str, str], str | None]:
    """Extract operation/phase/pipeline routing overrides from a JSON data string.

    Returns (routing, cleaned_data):
    - routing: dict with string values for any of "op", "phase", "pipeline"
      found in the data ("operation" is normalised to "op" for the dispatcher).
    - cleaned_data: original data with routing keys removed, or the original
      string unchanged if no routing keys were present (or data was not JSON).

    Used by the dispatcher so agents can embed routing alongside payload in a
    single JSON write instead of a separate session-config write per call.
    """
    if not data:
        return {}, data
    try:
        parsed: object = json.loads(data)
    except json.JSONDecodeError:
        return {}, data
    if not isinstance(parsed, dict):
        return {}, data
    parsed_dict = cast(dict[str, object], parsed)
    routing: dict[str, str] = {}
    for key in _ROUTING_KEYS:
        val = parsed_dict.get(key)
        if isinstance(val, str) and val:
            # "operation" → "op" so the dispatcher's existing key checks still work.
            canonical = "op" if key == "operation" else key
            routing[canonical] = val
    if not routing:
        return {}, data
    cleaned = {k: v for k, v in parsed_dict.items() if k not in _ROUTING_KEYS}
    return routing, json.dumps(cleaned) if cleaned else None


def parse_result_data(data: str | None) -> dict[str, object]:
    """Parse optional JSON data into a dict for payload update."""
    out: dict[str, object] = {}
    if not data:
        return out
    try:
        parsed: object = json.loads(data)
        if isinstance(parsed, dict):
            return cast(dict[str, object], parsed)
        return {"data": parsed}
    except json.JSONDecodeError:
        return {"data": data}


def atomic_write_json(target_file: Path, payload: dict[str, object]) -> None:
    temp_file = target_file.with_suffix(f"{target_file.suffix}.tmp")
    _ = temp_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    _ = temp_file.replace(target_file)


def _append_event_log(
    pipeline_dir: Path,
    phase: str,
    operation: str,
    data_keys: list[str],
    status: PhaseStatus | None = None,
    receipt: PhaseResultReceipt | None = None,
) -> None:
    entry = EventLogEntry(
        phase=phase,
        timestamp=now_iso(),
        operation=operation,
        data_keys=data_keys,
        status=status,
        receipt=receipt,
    )
    elog = event_log_path(pipeline_dir)
    with elog.open("a", encoding="utf-8") as stream:
        _ = stream.write(entry.model_dump_json())
        _ = stream.write("\n")


def _read_event_log_entries(pipeline_dir: Path) -> list[EventLogEntry]:
    elog = event_log_path(pipeline_dir)
    if not elog.exists():
        return []
    entries: list[EventLogEntry] = []
    for raw_line in elog.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            parsed: object = json.loads(line)
            entry = EventLogEntry.model_validate(parsed)
        except (json.JSONDecodeError, ValueError):
            continue
        entries.append(entry)
    return entries


def detect_incomplete_state(pipeline_dir: Path) -> list[str]:
    entries = _read_event_log_entries(pipeline_dir)
    write_phases = {
        entry.phase
        for entry in entries
        if entry.operation == "write" and entry.phase.strip()
    }
    incomplete_phases: list[str] = []
    for phase in sorted(write_phases):
        if not result_path(pipeline_dir, phase).exists():
            incomplete_phases.append(phase)
    return incomplete_phases


def _split_config_from_result(
    incoming: dict[str, object],
) -> tuple[dict[str, object], dict[str, object]]:
    """Separate phase config hints from phase result fields.

    Config keys (force_fresh, test_timeout, …) belong in the top-level
    ``config`` block of pipeline state, not mixed into the phase result
    record.  Returns (result_fields, config_fields).
    """
    result_fields = {k: v for k, v in incoming.items() if k not in PHASE_CONFIG_KEYS}
    config_fields = {k: v for k, v in incoming.items() if k in PHASE_CONFIG_KEYS}
    return result_fields, config_fields


def _state_phases(state: dict[str, object]) -> dict[str, object]:
    raw_phases = state.get("phases")
    if not isinstance(raw_phases, dict):
        return {}
    return {str(k): v for k, v in cast(dict[str, object], raw_phases).items()}


def _update_pipeline_config(
    state: dict[str, object], config_fields: dict[str, object]
) -> None:
    if not config_fields:
        return
    raw_config = state.get("config")
    config: dict[str, object] = (
        {str(k): v for k, v in cast(dict[str, object], raw_config).items()}
        if isinstance(raw_config, dict)
        else {}
    )
    config.update(config_fields)
    state["config"] = config


def _config_only(
    project_root: Path, pdir: Path, pipeline: str, config: dict[str, object]
) -> str:
    """Keep legacy write_result config updates separate from result publication."""
    sfile = state_path(pdir)
    with pipeline_state_lock(sfile):
        state = load_or_create_state(sfile, pipeline, project_root)
        _initialize_run(project_root, pdir, state, None)
        _update_pipeline_config(state, config)
        atomic_write_json(sfile, state)
    return json.dumps({"status": "ok", "pipeline_state": state})


def _write_result_payload_file(
    pipeline_dir: Path, phase: str, payload: dict[str, object]
) -> tuple[dict[str, object], Path]:
    rfile = result_path(pipeline_dir, phase)
    atomic_write_json(rfile, payload)
    return payload, rfile


def _running_payload(phase: str) -> dict[str, object]:
    return {
        "phase": phase,
        "status": PhaseStatus.RUNNING.value,
        "phase_status": PhaseStatus.RUNNING.value,
        "started_at": now_iso(),
    }


def _update_pipeline_state_file(
    pipeline_dir: Path,
    pipeline: str,
    phase: str,
    payload: dict[str, object],
    config_fields: dict[str, object],
    project_root: Path,
) -> dict[str, object]:
    sfile = state_path(pipeline_dir)
    # AI: the read-modify-write below must be atomic across threads. Before
    # this fix, an unlocked, non-atomic write_text() left a window where a
    # concurrent reader (another thread running this same function for a
    # different phase, or a slow subagent racing the orchestrator) could
    # read a stale phases dict and overwrite the other writer's phase.
    # See tests/tools/test_pipeline_handoff_race.py for the reproduction.
    with pipeline_state_lock(sfile):
        state = load_or_create_state(sfile, pipeline, project_root)
        _initialize_run(project_root, pipeline_dir, state, None)
        phases = _state_phases(state)
        phases[phase] = payload
        state["phases"] = phases
        state["last_updated"] = now_iso()
        _update_pipeline_config(state, config_fields)
        atomic_write_json(sfile, state)
    return state


def _record_phase_event_best_effort(
    project_root: Path,
    directory: Path,
    payload: dict[str, object],
    worker: Worker | None = None,
) -> None:
    """Record a phase transition in the experience store (never raises).

    Handoff-state call sites map onto node-status transitions as follows:
    op_mark_running -> RUNNING, op_write_result -> COMPLETED | FAILED,
    op_clear -> run-end "cleared", stale op_init -> run-end "abandoned".
    op_snapshot/op_rollback manage file state only — no node transition.
    """
    # AI: imported lazily so handoff I/O stays importable if experience is absent.
    from cortex.experience.recorder import record_phase_event
    from cortex.experience.workflow_history import record_transition

    node = record_phase_event(
        project_root,
        directory.parent.name,
        directory.name,
        str(payload["phase"]),
        str(payload["phase_status"]),
    )
    if node:
        record_transition(project_root, directory, node, payload, worker)


def _record_run_end_best_effort(project_root: Path, pipeline: str, reason: str) -> None:
    """Close the run window in the experience store (never raises)."""
    # AI: imported lazily so handoff I/O stays importable if experience is absent.
    from cortex.experience.recorder import record_run_end
    from cortex.experience.workflow_history import close_window

    close_window(project_root, pipeline_dir(project_root, pipeline), reason)

    _ = record_run_end(project_root, get_session_id(project_root), pipeline, reason)


def _append_write_event(
    pdir: Path,
    phase: str,
    incoming: dict[str, object],
    status: PhaseStatus,
    receipt: PhaseResultReceipt | None = None,
) -> str | None:
    """Append the write event; return an error JSON string on failure."""
    try:
        _append_event_log(
            pdir,
            phase=phase,
            operation="write",
            data_keys=sorted(incoming.keys()),
            status=status,
            receipt=receipt,
        )
    except OSError as exc:
        return json.dumps(
            {"status": OperationStatus.ERROR.value, "error": str(exc)}, indent=2
        )
    return None


def _publish_result(
    project_root: Path,
    pdir: Path,
    pipeline: str,
    phase: str,
    incoming: dict[str, object],
    event_status: PhaseStatus,
) -> str:
    from .pipeline_handoff_publication import RECEIPT_KEY, publication_receipt

    result_fields, config_fields = _split_config_from_result(incoming)
    payload: dict[str, object] = {
        **result_fields,
        "phase": phase,
        "completed_at": now_iso(),
        "phase_status": event_status.value,
    }
    receipt = publication_receipt(pdir, pipeline, phase, incoming, payload)
    payload[RECEIPT_KEY] = receipt.model_dump(mode="json")
    event_error = _append_write_event(pdir, phase, incoming, event_status, receipt)
    if event_error is not None:
        return event_error
    _, rfile = _write_result_payload_file(pdir, phase, payload)
    state = _update_pipeline_state_file(
        pdir, pipeline, phase, payload, config_fields, project_root
    )
    _record_phase_event_best_effort(project_root, pdir, payload)
    return _publication_response(rfile, phase, state, receipt)


def _publication_response(
    rfile: Path, phase: str, state: dict[str, object], receipt: PhaseResultReceipt
) -> str:
    response = dict(
        status="ok",
        result_file=str(rfile),
        phase=phase,
        pipeline_state=state,
        receipt=receipt.model_dump(mode="json"),
    )
    return json.dumps(response, indent=2)


def op_write_result(
    project_root: Path,
    pipeline: str,
    phase: str,
    data: str | None,
    *,
    replay: bool = False,
) -> str:
    """Publish normally, or replay only a missing/exact publication."""
    from .pipeline_handoff_publication import (
        publication_directory,
        validate_publication_request,
    )

    incoming = parse_result_data(data)
    try:
        validate_publication_request(incoming)
        pdir = (
            publication_directory(project_root, pipeline)
            if replay
            else pipeline_dir(project_root, pipeline)
        )
        if pdir is None:
            return PhaseResultVerification(
                status=PhaseResultStatus.UNCERTAIN, reason="No current run identity"
            ).model_dump_json()
        return _publish_locked(project_root, pdir, pipeline, phase, incoming, replay)
    except (OSError, ValueError, sqlite3.Error, PipelineClaimLockTimeout) as exc:
        return PhaseResultVerification(
            status=PhaseResultStatus.UNCERTAIN, reason=str(exc)
        ).model_dump_json(indent=2)


def _publish_locked(
    project_root: Path,
    pdir: Path,
    pipeline: str,
    phase: str,
    incoming: dict[str, object],
    replay: bool,
) -> str:
    from .pipeline_handoff_publication import verify_publication

    # AI: the fail-closed publication lock serializes history/result/manifest
    # with verification; the best-effort manifest lock cannot authorize replay.
    pdir.mkdir(parents=True, exist_ok=True)
    with pipeline_claim_lock(pdir.with_name(f".{pdir.name}-publication")):
        if replay:
            result = verify_publication(pdir, pipeline, phase, incoming)
            if result.status is not PhaseResultStatus.MISSING:
                return result.model_dump_json(indent=2)
        result, config = _split_config_from_result(incoming)
        try:
            if config:
                # AI: Only the checks phase consumes typed gate options. Other
                # phases can carry opaque legacy config that must replay exactly.
                if (pipeline, phase) == ("commit", "checks"):
                    validate_task(pipeline, phase, config)
                if not result and not replay:
                    return _config_only(project_root, pdir, pipeline, config)
            # AI: an exact historical publication above remains verifiable even if
            # its payload no longer qualifies to produce a new event.
            status = validate_result(pipeline, phase, result)
            if phase == "select" and status == PhaseStatus.COMPLETED:
                from cortex.experience.workflow_recovery import check_selection

                check_selection(project_root, pdir, result)
        except ValueError as exc:
            return json.dumps({"status": "error", "error": str(exc)})
        return _publish_result(project_root, pdir, pipeline, phase, incoming, status)


def _write_running_marker(
    pdir: Path, rfile: Path, payload: dict[str, object], phase: str
) -> str | None:
    """Write the running-marker file and its event log entry.

    Returns an error JSON string on failure, None on success.
    """
    try:
        atomic_write_json(rfile, payload)
        _append_event_log(
            pdir,
            phase=phase,
            operation="mark_running",
            data_keys=sorted(payload.keys()),
            status=PhaseStatus.RUNNING,
        )
    except OSError as exc:
        return json.dumps(
            {"status": OperationStatus.ERROR.value, "error": str(exc)}, indent=2
        )
    return None


def op_mark_running(
    project_root: Path, pipeline: str, phase: str, data: str | None = None
) -> str:
    """Mark phase as running and persist atomically for crash-safe resume."""
    pdir = pipeline_dir(project_root, pipeline)
    pdir.mkdir(parents=True, exist_ok=True)
    try:
        with pipeline_claim_lock(pdir.with_name(f".{pdir.name}-publication")):
            from cortex.experience.workflow_recovery import check_retry

            worker = Worker.model_validate_json(data or "{}")
            check_retry(project_root, pdir, phase, worker)
            if worker.create_path:
                worker.verify_output(project_root.resolve())
            return _mark_running(project_root, pdir, pipeline, phase, worker)
    except (OSError, ValueError, sqlite3.Error, PipelineClaimLockTimeout) as exc:
        return PhaseResultVerification(
            status=PhaseResultStatus.UNCERTAIN, reason=str(exc)
        ).model_dump_json()


def _mark_running(
    project_root: Path, pdir: Path, pipeline: str, phase: str, worker: Worker
) -> str:
    payload = _running_payload(phase)
    rfile = result_path(pdir, phase)
    write_error = _write_running_marker(pdir, rfile, payload, phase)
    if write_error is not None:
        return write_error
    state = _update_pipeline_state_file(
        pdir, pipeline, phase, payload, {}, project_root
    )
    _record_phase_event_best_effort(project_root, pdir, payload, worker)
    return json.dumps(
        {
            "status": "ok",
            "phase": phase,
            "result_file": str(rfile),
            "pipeline_state": state,
        },
        indent=2,
    )


def _phase_status_from_result_file(rfile: Path) -> PhaseStatus:
    try:
        parsed: object = json.loads(rfile.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return PhaseStatus.FAILED
    if not isinstance(parsed, dict):
        return PhaseStatus.FAILED
    payload = cast(dict[str, object], parsed)
    try:
        if payload.get("phase_status") == PhaseStatus.PENDING:
            return PhaseStatus.PENDING
        status = phase_outcome(payload.get("status"))
        projected = phase_outcome(payload.get("phase_status", status))
    except ValueError:
        return PhaseStatus.FAILED
    # AI: an explicit non-success always wins over a legacy inferred completion.
    return projected if status is PhaseStatus.COMPLETED else status


def _collect_phase_names_for_status(pdir: Path) -> set[str]:
    phase_names: set[str] = set()
    for task_file in pdir.glob("*-task.json"):
        phase_names.add(task_file.name.removesuffix("-task.json"))
    for result_file in pdir.glob("*-result.json"):
        phase_names.add(result_file.name.removesuffix("-result.json"))
    sfile = state_path(pdir)
    if not sfile.exists():
        return phase_names
    state_obj = _load_pipeline_state_fallback(sfile)
    if not isinstance(state_obj, dict):
        return phase_names
    phases_obj = cast(dict[str, object], state_obj).get("phases")
    if isinstance(phases_obj, dict):
        phase_names.update(
            str(name) for name in cast(dict[str, object], phases_obj).keys()
        )
    return phase_names


def _build_phase_statuses(pdir: Path, phase_names: set[str]) -> dict[str, str]:
    statuses: dict[str, str] = {}
    for phase in sorted(phase_names):
        rfile = result_path(pdir, phase)
        statuses[phase] = (
            _phase_status_from_result_file(rfile).value
            if rfile.exists()
            else PhaseStatus.PENDING.value
        )
    return statuses


def op_status(project_root: Path, pipeline: str) -> str:
    """Return current phase-status map for resume-aware agents."""
    pdir = pipeline_dir(project_root, pipeline)
    if not pdir.exists():
        return json.dumps(
            {"status": "ok", "pipeline": pipeline, "phases": {}}, indent=2
        )
    phase_names = _collect_phase_names_for_status(pdir)
    statuses = _build_phase_statuses(pdir, phase_names)

    return json.dumps(
        {"status": "ok", "pipeline": pipeline, "phases": statuses},
        indent=2,
    )


def op_read_state(project_root: Path, pipeline: str) -> str:
    """Read the full cumulative pipeline state."""
    pdir = pipeline_dir(project_root, pipeline)
    sfile = state_path(pdir)
    if not sfile.exists():
        return json.dumps(
            {
                "status": "not_found",
                "pipeline": pipeline,
                "session_id": get_session_id(project_root),
                "message": (
                    f"No pipeline state found for '{pipeline}'. "
                    "Call init or write_result first."
                ),
            },
            indent=2,
        )
    try:
        return sfile.read_text(encoding="utf-8")
    except OSError as e:
        return json.dumps(
            {"status": OperationStatus.ERROR.value, "error": str(e)}, indent=2
        )


def op_read_log(project_root: Path, pipeline: str) -> str:
    """Read append-only event log entries for a pipeline."""
    pdir = pipeline_dir(project_root, pipeline)
    entries = _read_event_log_entries(pdir)
    return json.dumps(
        {
            "status": "ok",
            "pipeline": pipeline,
            "entries": [entry.model_dump(mode="python") for entry in entries],
        },
        indent=2,
    )


def _clear_single_phase(
    project_root: Path, pdir: Path, pipeline: str, phase: str
) -> str:
    """Remove one phase's entry/files without touching the rest of the pipeline.

    # AI: callers such as persist_gate_feedback() clear a single scratch
    # phase (e.g. "gate_feedback") after a passing quality/docs gate. That
    # phase is unrelated to the orchestrator's accumulated select/code/
    # review/finalize/verify state for the *same* live pipeline, so this
    # must never fall through to the whole-directory rmtree below — doing
    # so previously destroyed every prior phase the instant a mid-run
    # quality gate passed (see investigate-pipeline-handoff-phase-state-
    # loss-during-long-running-subagent-calls.md Review Follow-Up Gaps).
    """
    sfile = state_path(pdir)
    with pipeline_state_lock(sfile):
        state = load_or_create_state(sfile, pipeline, project_root)
        phases = _state_phases(state)
        had_phase = phase in phases
        _ = phases.pop(phase, None)
        state["phases"] = phases
        state["last_updated"] = now_iso()
        atomic_write_json(sfile, state)
    for stale_file in (task_path(pdir, phase), result_path(pdir, phase)):
        stale_file.unlink(missing_ok=True)
    return json.dumps(
        {
            "status": "ok",
            "cleared_phase": phase,
            "pipeline": pipeline,
            "had_phase": had_phase,
        },
        indent=2,
    )


def op_clear(project_root: Path, pipeline: str, phase: str | None = None) -> str:
    """Remove the pipeline directory after a completed or abandoned run.

    When ``phase`` is given, only that phase's entry and files are removed;
    the rest of the pipeline's accumulated state is left untouched. Omit
    ``phase`` (the Cleanup-phase / do.md contract) to remove the whole
    pipeline directory.
    """
    pdir = pipeline_dir(project_root, pipeline)
    if not pdir.exists():
        return json.dumps(
            {
                "status": "ok",
                "message": "Pipeline directory did not exist",
                "pipeline": pipeline,
            },
            indent=2,
        )
    try:
        with pipeline_claim_lock(pdir.with_name(f".{pdir.name}-publication")):
            return _clear_existing_pipeline(project_root, pdir, pipeline, phase)
    except (OSError, PipelineClaimLockTimeout) as exc:
        return json.dumps({"status": OperationStatus.ERROR.value, "error": str(exc)})


def _clear_existing_pipeline(
    project_root: Path, pdir: Path, pipeline: str, phase: str | None
) -> str:
    if phase:
        return _clear_single_phase(project_root, pdir, pipeline, phase)
    # AI: run-end recording and file removal share the publication exclusion.
    _record_run_end_best_effort(project_root, pipeline, "cleared")
    shutil.rmtree(pdir)
    return json.dumps(
        {"status": "ok", "cleared": str(pdir), "pipeline": pipeline}, indent=2
    )


def op_snapshot(project_root: Path, paths: list[str]) -> str:
    """Snapshot provided file paths for current session."""
    session_id = get_session_id(project_root)
    cache = get_file_state_cache(session_id, project_root)
    snapshot_id = cache.snapshot([Path(path) for path in paths])
    return json.dumps(
        {"status": "ok", "snapshot_id": snapshot_id, "session_id": session_id},
        indent=2,
    )


def op_rollback(project_root: Path, snapshot_id: str) -> str:
    """Restore files from a session snapshot."""
    cache = get_file_state_cache(get_session_id(project_root), project_root)
    restored = cache.restore(snapshot_id)
    return json.dumps(
        {
            "status": "ok",
            "snapshot_id": snapshot_id,
            "restored": [str(p) for p in restored],
        },
        indent=2,
    )
