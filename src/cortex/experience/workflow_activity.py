"""One redacted observation per tool call inside an unambiguous active attempt."""

from __future__ import annotations

import asyncio
import os
import sqlite3
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel

from cortex.core.runtime_state import RuntimeDatabase, runtime_database_location
from cortex.core.runtime_state_git import project_state_key
from cortex.core.usage_context import get_current_project_root
from cortex.experience.models import new_experience_id

# AI: allowlist identifiers at collection and display. No tool arguments, result
# text, arbitrary extension names or exception messages belong in history.
TOOLS = frozenset(
    {
        "autofix",
        "compress_memory_bank",
        "ingest",
        "manage_file",
        "memory_wal",
        "plan",
        "propose_framework_optimization",
        "run_docs_gate",
        "run_quality_gate",
        "session",
        "think",
        "update_memory_bank",
        "write_artifact",
    }
)


class Outcome(StrEnum):
    RETURNED = "returned"
    ERROR = "error"
    CANCELLED = "cancelled"


class Call(BaseModel):
    database: Path
    run_id: str
    step_id: str
    attempt_id: str
    call_id: str
    outcome: Outcome = Outcome.ERROR

    def complete(self, cancelled: bool) -> None:
        self.outcome = Outcome.CANCELLED if cancelled else Outcome.RETURNED

    def key(self) -> tuple[str, str, str, str]:
        return self.run_id, self.step_id, self.attempt_id, self.call_id

    def finish(self) -> None:
        try:
            with closing(_connect(self.database)) as connection:
                _ = connection.execute(
                    "UPDATE workflow_calls SET finished=?, outcome=? "
                    + "WHERE run_id=? AND step_id=? AND attempt_id=? AND call_id=? "
                    + "AND finished IS NULL",
                    (datetime.now(UTC).isoformat(), self.outcome.value, *self.key()),
                )
                connection.commit()
        except (OSError, sqlite3.Error):
            # AI: a missing finish remains visibly incomplete, never retried as success.
            return


def _connect(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.as_uri()}?mode=rw", timeout=0.1, uri=True)


def start_call(root: Path, owner: str, tool: str) -> Call | None:
    """Attach only when one explicit running worker matches this process."""
    try:
        path = runtime_database_location(root, RuntimeDatabase.EXPERIENCE)
        with closing(_connect(path)) as connection:
            rows = connection.execute(
                "SELECT run_id, step_id, attempt_id FROM workflow_windows "
                + "WHERE project=? AND owner=? AND worker=? AND ended IS NULL LIMIT 2",
                (project_state_key(root.resolve()), owner, os.getpid()),
            ).fetchall()
            if len(rows) != 1 or tool not in TOOLS:
                return None
            run, step, attempt = rows[0]
            token = Call(
                database=path,
                run_id=run,
                step_id=step,
                attempt_id=attempt,
                call_id=new_experience_id(),
            )
            _ = connection.execute(
                "INSERT INTO workflow_calls(run_id,step_id,attempt_id,call_id,tool,started) "
                + "VALUES(?,?,?,?,?,?)",
                (*token.key(), tool, datetime.now(UTC).isoformat()),
            )
            connection.commit()
            return token
    except (ValueError, OSError, sqlite3.Error):
        return None


@asynccontextmanager
async def observe_tool(tool: str) -> AsyncIterator[Call | None]:
    root = get_current_project_root()
    owner = os.getenv("CORTEX_PIPELINE_SESSION_ID")
    if root is None or not owner or tool not in TOOLS:
        yield None
        return
    token = await asyncio.to_thread(start_call, root, owner, tool)
    try:
        yield token
    finally:
        if token is not None:
            await asyncio.to_thread(token.finish)
