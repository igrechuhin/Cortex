"""Read retained run windows without migration, claiming, or recovery."""

from __future__ import annotations

import sqlite3
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field

from cortex.core.runtime_state import RuntimeDatabase, runtime_database_location
from cortex.core.runtime_state_git import project_state_key
from cortex.experience.workflow_history import WorkflowRun, stored_run


class Closure(StrEnum):
    CLEARED = "cleared"
    ABANDONED = "abandoned"


class Window(BaseModel):
    run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    owner: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$")
    pipeline: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,128}$")
    ended: Closure | None

    def history(self, connection: sqlite3.Connection) -> WorkflowRun:
        run = stored_run(connection, self.run_id)
        if run.owner != self.owner or run.pipeline != self.pipeline:
            raise ValueError("Run identity mismatch")
        return run


def open_history(root: Path) -> sqlite3.Connection:
    path = runtime_database_location(root, RuntimeDatabase.EXPERIENCE)
    if not path.is_file():
        raise ValueError("Missing store")
    # AI: opening even mode=ro creates SQLite sidecars for a dormant WAL
    # database. Immutable is safe only for a database without pending WAL writes.
    wal = path.with_name(path.name + "-wal")
    shared = path.with_name(path.name + "-shm")
    params = "mode=ro"
    if not wal.exists():
        params += "&immutable=1"
    elif not shared.is_file():
        raise ValueError("Missing shared history")
    connection = sqlite3.connect(f"{path.as_uri()}?{params}", uri=True)
    _ = connection.execute("BEGIN")
    return connection


def select_window(
    connection: sqlite3.Connection,
    root: Path,
    pipeline: str,
    run_id: str | None,
    owner: str,
) -> Window:
    condition = "run_id=?" if run_id else "owner=? AND ended IS NULL"
    rows = connection.execute(
        "SELECT run_id, owner, ended FROM workflow_windows "
        + "WHERE project=? AND pipeline=? AND "
        + condition
        + " LIMIT 2",
        (project_state_key(root.resolve()), pipeline, run_id or owner),
    ).fetchall()
    if len(rows) != 1:
        raise ValueError("Run unavailable or ambiguous")
    execution, identity, ended = rows[0]
    return Window(run_id=execution, owner=identity, pipeline=pipeline, ended=ended)
