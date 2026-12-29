"""Retained history uses observation order, never current workflow definitions."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, computed_field

from cortex.experience.timeline_store import Window
from cortex.experience.workflow_activity import TOOLS
from cortex.experience.workflow_attempt import AttemptState
from cortex.experience.workflow_history import WorkflowRun
from cortex.experience.workflow_identity import digest

from .timeline_rows import Attempt, AttemptRow, ToolRow
from .timeline_stream import Discontinuity


class View(StrEnum):
    ATTEMPTS = "attempts"
    TOOLS = "tools"
    STREAM = "stream"


class PageCursor(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    offset: int = Field(gt=0, le=2**31 - 1)
    anchor: str = Field(pattern=r"^[a-f0-9]{64}$")


class Timeline(BaseModel):
    status: str = "ok"
    run_id: str
    lifecycle: str
    blocker: str | None
    decisions: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])
    attempts: list[AttemptRow] = Field(default_factory=list[AttemptRow])
    step_id: str | None = None
    attempt_id: str | None = None
    tools: list[ToolRow] | None = None
    cursor: PageCursor | None = None

    @computed_field
    @property
    def text(self) -> str:
        lines = [f"{self.run_id} {self.lifecycle} blocker {self.blocker or 'none'}"]
        lines.extend(row.text for row in self.attempts)
        if self.tools is not None:
            lines.extend(row.text for row in self.tools)
            if not self.tools:
                lines.append("Tool details unavailable")
        return "\n".join(lines)


def _attempts(run: WorkflowRun) -> list[Attempt]:
    # AI: preserve first observation order across interleaved phases. A later
    # attempt never supplies the missing finish of an earlier attempt.
    grouped: dict[tuple[str, str], Attempt] = {}
    latest: dict[str, Attempt] = {}
    for event in run.events:
        key = event.step_id, event.attempt_id
        if key in grouped:
            grouped[key].last = event
        else:
            if event.step_id in latest:
                latest[event.step_id].superseded = True
            latest[event.step_id] = grouped[key] = Attempt(first=event, last=event)
    return list(grouped.values())


def _calls(db: sqlite3.Connection, run_id: str, row: AttemptRow) -> None:
    row.tool_count, row.open_calls = db.execute(
        """SELECT count(*), count(*)-count(finished) FROM workflow_calls
           WHERE run_id=? AND step_id=? AND attempt_id=?""",
        (run_id, row.step_id, row.attempt_id),
    ).fetchone()


def _tool_page(
    db: sqlite3.Connection, result: Timeline, offset: int, limit: int
) -> list[ToolRow]:
    # cspell:ignore rowid
    rows = db.execute(
        """SELECT call_id,tool,started,finished,outcome FROM workflow_calls
           WHERE run_id=? AND step_id=? AND attempt_id=?
           ORDER BY rowid LIMIT ? OFFSET ?""",
        (result.run_id, result.step_id, result.attempt_id, limit, offset),
    )
    tools: list[ToolRow] = []
    for call, name, start, finish, outcome in rows:
        detail = ToolRow(
            call_id=call,
            tool=name if name in TOOLS else "custom",
            started=start,
            ended=finish,
            outcome=outcome if finish else None,
        )
        detail.measure()
        tools.append(detail)
    return tools


def _blocker(
    history: list[Attempt], pipeline: str, closed: bool, at: datetime
) -> str | None:
    for attempt in history:
        if not attempt.superseded and attempt.state(closed) in (
            AttemptState.FAILED,
            AttemptState.INTERRUPTED,
        ):
            item = attempt.project(pipeline, closed, at)
            decision = item.observation.decision
            detail = "" if decision == item.status else f" {decision}"
            return f"{item.phase} #{item.ordinal} {item.status}{detail}"
    return None


class Pagination(BaseModel):
    limit: int = Field(default=12, ge=1, le=24, strict=True)
    attempt_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")

    def cursor_at(self, run_id: str, offset: int) -> PageCursor:
        return PageCursor(
            offset=offset, anchor=digest([run_id, self.attempt_id, offset])
        )

    def project(
        self,
        db: sqlite3.Connection,
        window: Window,
        cursor: PageCursor | None,
        now: datetime | None = None,
    ) -> Timeline:
        if cursor and self.cursor_at(window.run_id, cursor.offset) != cursor:
            raise Discontinuity
        offset = cursor.offset if cursor else 0
        run = window.history(db)
        at = now or datetime.now(UTC)
        history = _attempts(run)
        lifecycle = window.ended or (
            "expired" if not run.remaining_seconds(at) else "live"
        )
        closed = window.ended is not None
        result = Timeline(
            run_id=run.run_id,
            lifecycle=lifecycle,
            blocker=_blocker(history, run.pipeline, closed, at),
        )
        result.decisions = [gate.projection() for gate in run.gates[-24:]]
        if run.gate and not run.gate.published:
            result.blocker = run.gate.state.value
        if self.attempt_id:
            self._details(db, history, result, offset)
        else:
            self._summary(db, history, result, offset, run.pipeline, closed, at)
        return result

    def _summary(
        self,
        db: sqlite3.Connection,
        history: list[Attempt],
        result: Timeline,
        offset: int,
        pipeline: str,
        closed: bool,
        at: datetime,
    ) -> None:
        page = history[offset : offset + self.limit]
        result.attempts = [item.project(pipeline, closed, at) for item in page]
        for row in result.attempts:
            _calls(db, result.run_id, row)
        if offset + self.limit < len(history):
            result.cursor = self.cursor_at(result.run_id, offset + self.limit)

    def _details(
        self,
        db: sqlite3.Connection,
        history: list[Attempt],
        result: Timeline,
        offset: int,
    ) -> None:
        matching = [
            item.last for item in history if item.last.attempt_id == self.attempt_id
        ]
        if len(matching) != 1:
            raise ValueError("Unknown attempt")
        result.step_id = matching[0].step_id
        result.attempt_id = self.attempt_id
        tools = _tool_page(db, result, offset, self.limit + 1)
        result.tools = tools[: self.limit]
        if len(tools) > self.limit:
            result.cursor = self.cursor_at(result.run_id, offset + self.limit)
