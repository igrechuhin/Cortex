"""An interrupted or failed attempt never restores the original retry allowance."""

import json
import os
from datetime import timedelta
from pathlib import Path

import pytest

from cortex.experience.workflow_attempt import AttemptState, Worker, worker_alive
from cortex.experience.workflow_history import read_run
from cortex.tools.session.pipeline_handoff_io import (
    op_init,
    op_mark_running,
    op_write_result,
)


def test_attempt_identity_survives_reopen(tmp_path: Path) -> None:
    settings = '{"workflow":{"retry_limit":2,"timeout_seconds":120}}'
    start = json.loads(op_init(tmp_path, "implement", settings))
    run_id = start["run_id"]
    _ = op_mark_running(tmp_path, "implement", "code")
    _ = op_write_result(tmp_path, "implement", "code", '{"status":"failed"}')

    run = read_run(tmp_path, run_id)
    assert run.events[0].state() == AttemptState.RUNNING
    assert run.events[1].state() == AttemptState.FAILED
    assert run.events[0].attempt_id == run.events[1].attempt_id
    assert run.remaining_seconds(run.started_at + timedelta(seconds=40)) == 80
    assert run.remaining_seconds(run.started_at + timedelta(seconds=150)) == 0

    _ = op_init(tmp_path, "implement", None)
    _ = op_mark_running(tmp_path, "implement", "code")
    _ = op_write_result(
        tmp_path,
        "implement",
        "code",
        '{"status":"passed","step_fully_complete":true,"files_changed":["x"]}',
    )
    events = read_run(tmp_path, run_id).events

    assert len({event.step_id for event in events}) == 1
    assert len({event.attempt_id for event in events}) == 2
    assert [event.ordinal for event in events] == [1, 1, 2, 2]
    assert [event.retry_remaining for event in events] == [2, 2, 1, 1]
    assert events[-1].decision == "review"
    assert events[-1].state() == AttemptState.COMPLETED
    assert len({event.node_id for event in events}) == 4


def test_effect_output_is_local_and_initially_absent(tmp_path: Path) -> None:
    worker = Worker(create_path="output")
    worker.verify_output(tmp_path)
    _ = (tmp_path / "output").write_text("already exists")

    for path in ("output", "../escaped", "/absolute"):
        with pytest.raises(ValueError, match="unsafe"):
            Worker(create_path=path).verify_output(tmp_path)
    with pytest.raises(ValueError, match="Unresolved"):
        Worker().verify_output(tmp_path)
    assert worker_alive(os.getpid(), "foreign-host")


def test_decisions_bind_publication(tmp_path: Path) -> None:
    start = json.loads(op_init(tmp_path, "implement", None))
    _ = op_write_result(
        tmp_path,
        "implement",
        "select",
        '{"status":"complete","selected_step":"do not persist"}',
    )
    _ = op_write_result(
        tmp_path,
        "implement",
        "code",
        '{"status":"passed","step_fully_complete":false,"files_changed":["private"]}',
    )
    _ = op_write_result(
        tmp_path,
        "implement",
        "review",
        '{"status":"complete","review_outcome":"no_gaps","gaps":[]}',
    )
    run = read_run(tmp_path, start["run_id"])

    assert [item.decision for item in run.events] == [
        "completed",
        "continue",
        "no_gaps",
    ]
    assert list(run.latest_by_phase()) == ["select", "code", "review"]
    assert "do not persist" not in run.model_dump_json()
    assert '"private"' not in run.model_dump_json()
