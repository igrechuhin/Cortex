"""Run history stays independent of live projections and current sources."""

import json
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import pytest

from cortex.core.usage_context import get_current_project_root, set_current_project_root
from cortex.experience.timeline_store import Closure, open_history, select_window
from cortex.experience.workflow_activity import Outcome, observe_tool, start_call
from cortex.tools.session.pipeline_handoff_io import (
    op_clear,
    op_init,
    op_mark_running,
    op_write_result,
)


def test_exact_run_windows_exclude_foreign_history(tmp_path: Path) -> None:
    first = json.loads(op_init(tmp_path, "implement", None))
    _ = op_mark_running(tmp_path, "implement", "code")
    _ = op_write_result(tmp_path, "implement", "code", '{"status":"failed"}')
    _ = op_clear(tmp_path, "implement")
    second = json.loads(op_init(tmp_path, "implement", None))
    owner = first["session_id"]

    with closing(open_history(tmp_path)) as db:
        old = select_window(db, tmp_path, "implement", first["run_id"], "")
        new = select_window(db, tmp_path, "implement", None, owner)
        assert old.ended == Closure.CLEARED and new.ended is None
        assert new.run_id == second["run_id"] != old.run_id
        assert [e.status for e in old.history(db).events] == ["running", "failed"]
        assert not new.history(db).events
        with pytest.raises(ValueError):
            _ = select_window(db, tmp_path / "other", "implement", old.run_id, "")
        with pytest.raises(ValueError):
            _ = select_window(db, tmp_path, "commit", old.run_id, "")
        with pytest.raises(ValueError):
            _ = select_window(db, tmp_path, "implement", None, "foreign")
        with pytest.raises(ValueError):
            _ = old.model_copy(update={"owner": "foreign"}).history(db)


def test_missing_history_does_not_create_or_migrate(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _ = open_history(tmp_path)
    assert not list(tmp_path.iterdir())
    assert start_call(tmp_path, "absent", "plan") is None


async def test_real_dispatch_traces_return_cancel_and_failure(tmp_path: Path) -> None:
    from cortex.core.mcp_stability import CANCELLED_RESPONSE_JSON, mcp_tool_wrapper

    @mcp_tool_wrapper()
    async def plan() -> str:
        return "unreachable"

    owner = json.loads(op_init(tmp_path, "implement", None))["session_id"]
    _ = op_mark_running(tmp_path, "implement", "code")
    previous = get_current_project_root()
    set_current_project_root(tmp_path)
    try:
        with patch("cortex.core.mcp_stability.with_mcp_stability") as execute:
            execute.side_effect = ["ok", CANCELLED_RESPONSE_JSON, RuntimeError()]
            assert await plan() == "ok"
            assert await plan() == CANCELLED_RESPONSE_JSON
            with pytest.raises(RuntimeError):
                _ = await plan()
        assert start_call(tmp_path, owner, "private") is None
        async with observe_tool("pipeline_handoff") as call:
            assert call is None
    finally:
        set_current_project_root(previous)

    with closing(open_history(tmp_path)) as db:
        rows = db.execute(
            "SELECT outcome FROM workflow_calls ORDER BY started"
        ).fetchall()
        assert rows == [(Outcome.RETURNED,), (Outcome.CANCELLED,), (Outcome.ERROR,)]


def test_no_guess_when_two_attempts_are_active(tmp_path: Path) -> None:
    owner = json.loads(op_init(tmp_path, "implement", None))["session_id"]
    _ = op_mark_running(tmp_path, "implement", "code")
    assert start_call(tmp_path, owner, "think") is not None
    _ = op_mark_running(tmp_path, "implement", "review")
    assert start_call(tmp_path, owner, "think") is None
    _ = op_clear(tmp_path, "implement")
    assert start_call(tmp_path, owner, "think") is None
