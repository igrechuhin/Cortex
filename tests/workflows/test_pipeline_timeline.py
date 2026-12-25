"""Check compact and structured views against retained, real handoff evidence."""

from __future__ import annotations

import json
from collections.abc import Iterator
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from pydantic import BaseModel

from cortex.core.runtime_state import RuntimeDatabase, runtime_database_location
from cortex.core.usage_context import get_current_project_root, set_current_project_root
from cortex.experience.timeline_store import open_history, select_window
from cortex.experience.workflow_activity import Call, Outcome, start_call
from cortex.experience.workflow_history import read_run
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from cortex.tools.session.pipeline_handoff_io import (
    op_clear,
    op_init,
    op_mark_running,
    op_write_result,
)
from cortex.tools.session.timeline_projection import Pagination, Timeline

PRIVATE = "private-sentinel"


class Running(BaseModel):
    root: Path
    run_id: str
    session_id: str
    pipeline_dir: Path

    def start(self, phase: str = "code") -> None:
        raw = op_mark_running(self.root, "implement", phase)
        assert json.loads(raw)["status"] == "ok"

    def write(self, phase: str = "code", **fields: object) -> None:
        data = {"status": "failed", "notes": PRIVATE, **fields}
        raw = op_write_result(self.root, "implement", phase, json.dumps(data))
        assert json.loads(raw)["status"] == "ok"

    def call(self, name: str) -> Call:
        token = start_call(self.root, self.session_id, name)
        assert token is not None
        return token


def _init(root: Path) -> Running:
    return Running(root=root, **json.loads(op_init(root, "implement", None)))


@pytest.fixture()
def run(tmp_path: Path) -> Iterator[Running]:
    previous = get_current_project_root()
    set_current_project_root(tmp_path)
    try:
        yield _init(tmp_path)
    finally:
        set_current_project_root(previous)


async def _page(**data: object) -> Timeline:
    raw = await pipeline_handoff("timeline", "implement", data=data)
    assert PRIVATE not in raw and len(raw.encode()) <= 65536
    return Timeline.model_validate_json(raw)


async def test_real_attempt_order_retries_and_blocker(run: Running) -> None:
    run.start()
    run.start("review")
    run.write()
    run.write("review", status="complete", review_outcome="gaps_found", gaps=[PRIVATE])
    initial = await _page()
    assert [r.phase for r in initial.attempts] == ["code", "review"]
    assert initial.blocker == "code #1 failed"
    assert "gaps_found" in initial.text
    run.start()
    run.write(status="passed", step_fully_complete=True, files_changed=[PRIVATE])
    retried = await _page(run_id=run.run_id)

    assert retried.blocker == "review #1 failed gaps_found"
    assert [r.ordinal for r in retried.attempts] == [1, 1, 2]
    assert "retry after failure" in retried.text
    assert retried.attempts[-1].observation.decision == "review"


async def test_real_review_partial_and_reuse_invalidation(run: Running) -> None:
    run.write(status="passed", step_fully_complete=False, files_changed=[])
    assert "partial work" in (await _page()).text
    run.write(status="passed", step_fully_complete=True, files_changed=[])
    run.write(reused_ordered_verification=True)
    run.write(invalidated=True)
    run.write()
    page = await _page()
    assert "reused verification" in page.text
    assert "invalidated evidence" in page.text
    assert "retry after failure" in page.text


def test_interval_math_and_missing_evidence(run: Running) -> None:
    run.start()
    run.write()
    run.start()
    run.write("review")
    stored = read_run(run.root, run.run_id)
    when = datetime(2026, 12, 25, tzinfo=UTC)
    for offset, event in enumerate(stored.events):
        event.observed_at = when + timedelta(seconds=offset * 3)
    now = when + timedelta(seconds=11)
    with closing(open_history(run.root)) as db:
        window = select_window(db, run.root, "implement", run.run_id, "")
        with patch.object(type(window), "history", return_value=stored):
            result = Pagination().project(db, window, None, now)

    completed, active, gap = result.attempts
    assert completed.timing == "measured" and completed.seconds == 3
    assert active.timing == "elapsed" and active.seconds == 5
    assert gap.timing == "unknown" and gap.seconds is None


async def test_interrupted_and_superseded_attempts_remain_distinct(
    run: Running,
) -> None:
    run.start()
    with patch("cortex.experience.workflow_attempt.worker_alive", return_value=False):
        page = await _page()
    assert page.attempts[0].status == "interrupted"
    assert page.attempts[0].seconds is None
    assert page.blocker and "interrupted" in page.blocker
    _ = op_clear(run.root, "implement")
    closed = await _page(run_id=run.run_id)
    assert closed.lifecycle == "cleared"
    assert closed.attempts[0].status == "interrupted"


async def test_completed_run_ignores_changes_to_inputs(run: Running) -> None:
    run.write(status="passed", step_fully_complete=True, files_changed=[PRIVATE])
    _ = op_clear(run.root, "implement")
    before = await _page(run_id=run.run_id)
    other = _init(run.root)
    other.write()
    with (
        patch(
            "cortex.experience.workflow_identity.WorkflowIdentity.capture",
            side_effect=AssertionError,
        ),
        patch(
            "cortex.experience.workflow_identity.WorkflowIdentity.check",
            side_effect=AssertionError,
        ),
        patch(
            "cortex.experience.workflow_history.read_manifest",
            side_effect=AssertionError,
        ),
        patch(
            "cortex.experience.workflow_attempt.worker_alive",
            side_effect=AssertionError,
        ),
    ):
        after = await _page(run_id=run.run_id)
    assert before == after and before.lifecycle == "cleared"
    assert before.run_id != (await _page()).run_id


async def test_long_history_and_foreign_cursor(run: Running) -> None:
    for _ in range(30):
        run.write()
    page = await _page(limit=4)
    assert page.cursor is not None
    initial = page.cursor.model_dump()
    ids: list[str] = []
    while True:
        assert len(page.attempts) <= 4
        ids.extend(item.attempt_id for item in page.attempts)
        if page.cursor is None:
            break
        page = await _page(limit=4, cursor=page.cursor.model_dump())
    assert ids == [event.attempt_id for event in read_run(run.root, run.run_id).events]
    _ = op_clear(run.root, "implement")
    _ = _init(run.root)
    raw = await pipeline_handoff("timeline", "implement", data={"cursor": initial})
    assert json.loads(raw)["status"] == "discontinuity"


async def _details(token: Call, **extra: object) -> Timeline:
    return await _page(
        run_id=token.run_id, view="tools", attempt_id=token.attempt_id, **extra
    )


async def test_interleaved_calls_finish_out_of_order(run: Running) -> None:
    run.start()
    first = run.call("plan")
    second = run.call("session")
    second.complete(False)
    second.finish()
    summary = await _page()
    assert summary.attempts[0].tool_count == 2 and summary.attempts[0].open_calls == 1
    assert not summary.tools and first.call_id not in summary.text
    details = await _details(first, limit=1)
    assert details.tools and details.tools[0].call_id == first.call_id
    assert "incomplete" in details.text and details.cursor
    more = await _details(first, limit=1, cursor=details.cursor.model_dump())
    assert more.tools and more.tools[0].outcome == Outcome.RETURNED
    assert more.tools[0].call_id == second.call_id and more.tools[0].seconds is not None
    first.complete(True)
    first.finish()
    first.complete(False)
    first.finish()
    both = await _details(first)
    assert both.tools and [tool.outcome for tool in both.tools] == [
        "cancelled",
        "returned",
    ]


async def test_call_keys_scoped_to_run_step_and_attempt(run: Running) -> None:
    run.start()
    first = run.call("session")
    with patch(
        "cortex.experience.workflow_activity.new_experience_id",
        return_value=first.call_id,
    ):
        run.write()
        run.start()
        second = run.call("plan")
        _ = op_clear(run.root, "implement")
        other = _init(run.root)
        other.start()
        third = other.call("think")
    second.complete(False)
    second.finish()
    first.finish()
    assert first.call_id == second.call_id == third.call_id
    assert "error" in (await _details(first)).text
    assert "returned" in (await _details(second)).text
    assert "incomplete" in (await _details(third)).text


async def test_unavailable_tool_logs_explicit(run: Running) -> None:
    run.start()
    page = await _page()
    result = await _page(attempt_id=page.attempts[0].attempt_id, view="tools")
    assert result.tools == [] and "unavailable" in result.text


def _snapshot(root: Path) -> dict[Path, bytes]:
    path = runtime_database_location(root, RuntimeDatabase.EXPERIENCE)
    paths = [*root.rglob("*"), *path.parent.iterdir()]
    return {file: file.read_bytes() for file in paths if file.is_file()}


async def test_expired_read_no_mutations_or_claims(run: Running) -> None:
    run.start()
    before = _snapshot(run.root)
    with (
        patch(
            "cortex.experience.workflow_history.WorkflowRun.remaining_seconds",
            return_value=0,
        ),
        patch(
            "cortex.core.mcp_stability._run_tool_with_telemetry",
            side_effect=AssertionError,
        ),
        patch(
            "cortex.tools.session.pipeline_handoff._dispatch_sync",
            side_effect=AssertionError,
        ),
        patch(
            "cortex.tools.session.pipeline_handoff_session.get_session_id",
            side_effect=AssertionError,
        ),
    ):
        result = await _page()
    assert result.lifecycle == "expired" and _snapshot(run.root) == before


@pytest.mark.parametrize(
    "data",
    [
        {"view": "tools"},
        {"attempt_id": "f" * 32},
        {"view": "tools", "attempt_id": "f" * 32},
        {"run_id": "a" * 32},
        {"run_id": PRIVATE},
        {"limit": 25},
        {"limit": 0},
        {"operation": "clear"},
    ],
)
async def test_invalid_requests_are_passive_and_redacted(
    run: Running, data: object
) -> None:
    before = _snapshot(run.root)
    raw = await pipeline_handoff("timeline", "implement", data=data)
    assert json.loads(raw)["status"] in {"unavailable", "error"} and PRIVATE not in raw
    assert _snapshot(run.root) == before


async def test_sibling_requires_explicit_execution_without_ownership(
    run: Running,
) -> None:
    run.write()
    before = _snapshot(run.root)
    with patch.dict("os.environ", {"CORTEX_PIPELINE_SESSION_ID": "another"}):
        implicit = await pipeline_handoff("timeline", "implement")
        explicit = await _page(run_id=run.run_id)
    assert json.loads(implicit)["status"] == "unavailable"
    assert explicit.run_id == run.run_id and _snapshot(run.root) == before


async def test_detail_and_summary_hide_unrecognized_names(run: Running) -> None:
    import sqlite3

    run.start()
    token = run.call("plan")
    with closing(sqlite3.connect(token.database)) as db:
        _ = db.execute("UPDATE workflow_calls SET tool=?", (PRIVATE,))
        db.commit()
    details = await _details(token)
    assert details.tools and details.tools[0].tool == "custom"
    assert "custom" in details.text and PRIVATE not in details.model_dump_json()


async def test_tool_details_fail_closed_for_missing_database(run: Running) -> None:
    run.start()
    token = run.call("plan")
    with patch("cortex.experience.workflow_activity._connect", side_effect=OSError):
        token.finish()
    assert "incomplete" in (await _details(token)).text
