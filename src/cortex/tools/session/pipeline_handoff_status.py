"""Project phase publications alongside their separately verified decision checkpoint."""

import json
import sqlite3
from pathlib import Path
from typing import cast

from cortex.core.phase_outcomes import PhaseStatus, phase_outcome
from cortex.experience.workflow_history import current_run, read_manifest

from .pipeline_handoff_io import pipeline_dir, result_path, state_path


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


def _collect_phase_names_for_status(pdir: Path, state: dict[str, object]) -> set[str]:
    phase_names: set[str] = set()
    for task_file in pdir.glob("*-task.json"):
        phase_names.add(task_file.name.removesuffix("-task.json"))
    for result_file in pdir.glob("*-result.json"):
        phase_names.add(result_file.name.removesuffix("-result.json"))
    phases_obj = state.get("phases")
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
    """Return current phase status, maintaining the original attempt evidence."""
    directory = pipeline_dir(project_root, pipeline)
    try:
        state = read_manifest(directory) if state_path(directory).is_file() else {}
        phases = _collect_phase_names_for_status(directory, state)
        result: dict[str, object] = {
            "status": "ok",
            "pipeline": pipeline,
            "phases": _build_phase_statuses(directory, phases),
        }
        if state.get("workflow_run_id"):
            gate = current_run(project_root, directory, state).gate
            if gate:
                result["gate"] = gate.projection()
        return json.dumps(result, indent=2)
    except (OSError, ValueError, sqlite3.Error):
        return json.dumps({"status": "error", "error": "Unverified run"})
