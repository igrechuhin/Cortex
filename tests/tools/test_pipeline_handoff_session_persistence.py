"""Regression tests: pipeline_handoff phase-state must survive a session-id
env var loss (e.g. an MCP server process restart during a long-running
subagent call).

Root cause: ``get_session_id()`` cached the session id only in
``os.environ``. If the MCP server process backing the orchestrator's
connection was recycled between two ``pipeline_handoff`` calls, the next
call ran in a fresh process with no ``CORTEX_SESSION_ID``, minted a
brand-new random id, and silently resolved to an empty pipeline directory —
orphaning every phase already written under the old session id.

The fix records run ids in the on-disk ownership registry
(``.cortex/.session/.pipeline-runs.json``): a process that lost its env id
re-adopts its own run, and a restarted process adopts a dead-owned
incomplete run instead of diverging. See
``cortex.tools.session.pipeline_handoff_session`` and
``tests/tools/test_pipeline_handoff_concurrent_runs.py`` for the
concurrent-sibling cases.
"""

import json
import os
from pathlib import Path
from typing import cast

import pytest

from cortex.tools.session.pipeline_handoff import pipeline_handoff
from tests.tools.pipeline_handoff_test_support import (
    patch_pipeline_handoff_project_root,
)

_ENV_KEY = "CORTEX_PIPELINE_SESSION_ID"
_AGENT_ENV_KEY = "CORTEX_SESSION_ID"


def _reset_session_env() -> None:
    """Undo get_session_id()'s direct (non-monkeypatch) os.environ mutation.

    ``get_session_id`` writes ``os.environ[_ENV_KEY]`` directly rather than
    through ``monkeypatch``, so pytest's automatic fixture teardown cannot
    revert it. Each test calls this explicitly on both ends.
    """
    _ = os.environ.pop(_ENV_KEY, None)


def _simulate_process_restart(monkeypatch: pytest.MonkeyPatch) -> None:
    """Simulate a fresh MCP server process: no cached session id in-process."""
    monkeypatch.delenv(_ENV_KEY, raising=False)


async def _write_phase(pipeline: str, phase: str, data: str) -> dict[str, object]:
    raw = await pipeline_handoff(
        operation="write", pipeline=pipeline, phase=phase, data=data
    )
    return cast(dict[str, object], json.loads(raw))


def _pipeline_state(result: dict[str, object]) -> dict[str, object]:
    """Narrow ``result["pipeline_state"]`` to a typed dict."""
    state = result["pipeline_state"]
    assert isinstance(state, dict)
    return cast(dict[str, object], state)


def _phases(result: dict[str, object]) -> dict[str, object]:
    """Narrow ``result["pipeline_state"]["phases"]`` to a typed dict."""
    phases = _pipeline_state(result)["phases"]
    assert isinstance(phases, dict)
    return cast(dict[str, object], phases)


@pytest.mark.asyncio
async def test_phases_survive_session_env_loss_between_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """write(select) -> simulated restart -> write(code) -> both phases visible."""
    _reset_session_env()
    patch_pipeline_handoff_project_root(monkeypatch, tmp_path)
    try:
        init_r = json.loads(
            await pipeline_handoff(operation="init", pipeline="implement")
        )
        assert init_r["status"] == "ok"

        select_r = await _write_phase(
            "implement",
            "select",
            '{"selected_step": "test task", "status": "complete"}',
        )
        assert "select" in _phases(select_r)

        # AI: simulate the long-subagent-call gap: the orchestrator's own
        # MCP server process is recycled and loses its in-memory session cache.
        _simulate_process_restart(monkeypatch)

        code_r = await _write_phase(
            "implement",
            "code",
            '{"step_fully_complete": true, "files_changed": ["main.py"], "status": "complete"}',
        )
        phases = _phases(code_r)
        assert "select" in phases, f"select lost: {phases}"
        assert "code" in phases
    finally:
        _reset_session_env()


@pytest.mark.asyncio
async def test_session_id_recovered_after_env_loss(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fresh process (env var gone) resolves the same session id as before."""
    _reset_session_env()
    patch_pipeline_handoff_project_root(monkeypatch, tmp_path)
    try:
        init_r = json.loads(
            await pipeline_handoff(operation="init", pipeline="implement")
        )
        original_session_id = init_r["session_id"]

        _simulate_process_restart(monkeypatch)

        status_r = await _write_phase(
            "implement",
            "select",
            '{"selected_step": "test task", "status": "complete"}',
        )
        recovered_id = _pipeline_state(status_r)["session_id"]
        assert recovered_id == original_session_id
    finally:
        _reset_session_env()


@pytest.mark.asyncio
async def test_explicit_env_var_still_takes_precedence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An explicit CORTEX_PIPELINE_SESSION_ID (e.g. test isolation) wins over the marker."""
    _reset_session_env()
    patch_pipeline_handoff_project_root(monkeypatch, tmp_path)
    monkeypatch.setenv(_ENV_KEY, "explicit-override")
    try:
        init_r = json.loads(
            await pipeline_handoff(operation="init", pipeline="implement")
        )
        assert init_r["session_id"] == "explicit-override"
    finally:
        _reset_session_env()


@pytest.mark.asyncio
async def test_pipeline_identity_does_not_latch_agent_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Resolving pipeline identity must never touch CORTEX_SESSION_ID.

    Regression: the resolver used to latch the project-global marker id into
    CORTEX_SESSION_ID, fusing every concurrent MCP server process into one
    agent identity — sibling sessions then overwrote each other's registry
    entry and list_concurrent_sessions() excluded it for everyone.
    """
    _reset_session_env()
    _ = os.environ.pop(_AGENT_ENV_KEY, None)
    patch_pipeline_handoff_project_root(monkeypatch, tmp_path)
    try:
        init_r = json.loads(
            await pipeline_handoff(operation="init", pipeline="implement")
        )
        assert init_r["session_id"]
        assert os.environ.get(_ENV_KEY) == init_r["session_id"]
        # Agent identity (if anything minted one this process) must never be
        # the pipeline id — that fusion was the sibling-invisibility bug.
        assert os.environ.get(_AGENT_ENV_KEY) != init_r["session_id"]
    finally:
        _reset_session_env()
        _ = os.environ.pop(_AGENT_ENV_KEY, None)
