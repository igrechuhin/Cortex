"""Bounded passive reads behind the existing pipeline_handoff operation."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

from pydantic import ConfigDict, Field, ValidationError

from cortex.experience.timeline_store import open_history, select_window

from .pipeline_handoff_session import passive_session_id
from .timeline_projection import PageCursor, Pagination, View
from .timeline_stream import Discontinuity, StreamCursor, stream_page


class Query(Pagination):
    model_config = ConfigDict(extra="forbid")
    view: View = View.ATTEMPTS
    run_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    cursor: PageCursor | StreamCursor | None = None

    def read(self, root: Path, pipeline: str) -> str:
        if (self.view == View.TOOLS) != bool(self.attempt_id):
            raise ValueError("Use one attempt for tool details")
        owner = "" if self.run_id else passive_session_id(root)
        with closing(open_history(root)) as db:
            window = select_window(db, root, pipeline, self.run_id, owner)
            if self.view == View.STREAM:
                if isinstance(self.cursor, PageCursor):
                    raise Discontinuity
                return stream_page(root, window, self.limit, self.cursor)
            if isinstance(self.cursor, StreamCursor):
                raise Discontinuity
            return self.project(db, window, self.cursor).model_dump_json()


def timeline(root: Path, pipeline: str, data: object) -> str:
    try:
        query = (
            Query.model_validate_json(data)
            if isinstance(data, str)
            else Query.model_validate({} if data is None else data)
        )
    except ValidationError:
        return json.dumps({"status": "error", "reason": "Invalid timeline request"})
    try:
        raw = query.read(root, pipeline)
        if len(raw.encode()) > 65536:
            raise ValueError("Response too large")
        return raw
    except (OSError, ValueError, sqlite3.Error, OverflowError) as exc:
        if query.cursor or isinstance(exc, Discontinuity):
            return json.dumps(
                {
                    "status": "discontinuity",
                    "reason": "Discard the cursor and inspect retained attempts by run_id before starting a new stream.",
                }
            )
        return json.dumps(
            {
                "status": "unavailable",
                "reason": "No verified timeline for this run or attempt",
            }
        )
