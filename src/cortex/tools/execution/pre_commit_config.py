"""Pipeline phase config reading helpers for pre-commit zero-arg tools."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import cast

from cortex.core.path_resolver import CortexResourceType, get_cortex_path


def _merge_task_data(
    data: object, defaults: dict[str, object], passive: bool
) -> dict[str, object]:
    """Merge parsed JSON task data into defaults, keeping only known keys."""
    if not isinstance(data, dict):
        if passive:
            raise ValueError("Invalid gate task")
        return defaults
    merged = dict(defaults)
    updates: dict[str, object] = {}
    for k, v in cast(dict[object, object], data).items():
        if isinstance(k, str) and k in defaults:
            updates[k] = v
    merged.update(updates)
    return merged


def _verify_passive_task(root: Path, task_path: Path) -> None:
    if not task_path.resolve().is_relative_to(root.resolve()) or task_path.is_symlink():
        raise ValueError("Invalid task location")
    if task_path.exists() and (
        not task_path.is_file() or task_path.stat().st_size > 262144
    ):
        raise ValueError("Unsupported task file")


def _read_pipeline_task(
    root: Path,
    pipeline: str,
    phase: str,
    defaults: dict[str, object],
    session_id: str | None = None,
) -> tuple[dict[str, object], int | None]:
    from cortex.tools.session.pipeline_handoff_session import get_session_id

    passive = session_id is not None
    if session_id is None:
        session_id = get_session_id(root, mint=False)
    if not session_id:
        return defaults, None
    session_root = get_cortex_path(root, CortexResourceType.SESSION)
    task_path = session_root / session_id / pipeline / f"{phase}-task.json"
    if passive:
        _verify_passive_task(root, task_path)
    try:
        with task_path.open(encoding="utf-8") as task:
            data: object = json.load(task)
            # AI: Read the timestamp of the same file snapshot as the JSON.
            written = os.fstat(task.fileno()).st_mtime_ns
    except FileNotFoundError:
        return defaults, None
    except (OSError, json.JSONDecodeError):
        if passive:
            raise
        return defaults, None
    return _merge_task_data(data, defaults, passive), written


def read_pipeline_phase_config(
    root: Path,
    pipeline: str,
    phase: str,
    defaults: dict[str, object],
    session_id: str | None = None,
) -> dict[str, object]:
    """Read config for a pipeline phase from its task file. Falls back to defaults."""
    return _read_pipeline_task(root, pipeline, phase, defaults, session_id)[0]


def prefer_newer_fix_checks(
    root: Path,
    defaults: dict[str, object],
    commit: dict[str, object],
    fix_intents: tuple[str, ...],
    session_id: str | None = None,
) -> dict[str, object]:
    """Use the latest explicit Fix scope without removing the Commit task."""
    fix, fix_time = _read_pipeline_task(root, "fix", "checks", defaults, session_id)
    intent = fix.get("gate_intent")
    if fix_time is None or intent is None:
        return commit
    current_commit, commit_time = _read_pipeline_task(
        root, "commit", "checks", defaults, session_id
    )
    if commit_time is not None and commit_time > fix_time:
        return current_commit
    # AI: An explicit Fix task must never activate a stale Commit authorization,
    # even when the newer scope is malformed or shares the same timestamp.
    if intent not in fix_intents:
        raise ValueError("Unsupported Fix quality gate scope")
    return fix


def as_int(value: object, default: int) -> int:
    """Return int value for config scalar input, or default."""
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return default
    return default


def as_float(value: object, default: float) -> float:
    """Return float value for config scalar input, or default."""
    if isinstance(value, bool):
        return float(value)
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return default
    return default


def as_bool(value: object, default: bool) -> bool:
    """Return bool value for common config inputs, or default."""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "on"}:
            return True
        if normalized in {"0", "false", "no", "off"}:
            return False
        return default
    return default
