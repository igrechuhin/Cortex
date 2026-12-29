"""One recovery record per run in the same SQLite store as its phase nodes."""

from __future__ import annotations

import hashlib
import json
import platform
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

from pydantic import BaseModel, ConfigDict, Field

from cortex.core.phase_outcomes import PhaseStatus
from cortex.core.runtime_state import (
    RuntimeDatabase,
    experience_db_path,
    runtime_database_location,
)
from cortex.core.runtime_state_git import project_state_key
from cortex.experience.models import new_experience_id
from cortex.experience.schema import migrate
from cortex.experience.workflow_attempt import Transition, Worker, transition
from cortex.experience.workflow_dependencies import (
    WorkflowDependency,
    collect_dependencies,
)
from cortex.experience.workflow_identity import (
    WorkflowIdentity,
    WorkflowOptions,
    digest,
)
from cortex.experience.workflow_wait import WorkflowGate


class WorkflowRun(BaseModel):
    """The owner may span multiple cleared runs. Never reuse a run ID."""

    model_config = ConfigDict(extra="forbid")
    version: int = Field(default=1, ge=1, le=1)
    run_id: str = Field(default_factory=new_experience_id, pattern=r"^[0-9a-f]{32}$")
    owner: str
    pipeline: str
    identity: WorkflowIdentity
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    rerun_of: str | None = None
    events: list[Transition] = Field(default_factory=list[Transition])
    gates: list[WorkflowGate] = Field(default_factory=list[WorkflowGate])
    log_digest: str | None = None
    config_digest: str | None = None

    @property
    def gate(self) -> WorkflowGate | None:
        return self.gates[-1] if self.gates else None

    def remaining_seconds(self, now: datetime | None = None) -> float:
        until = now or datetime.now(UTC)
        elapsed = until - self.started_at
        for gate in self.gates:
            end = min(until, gate.ended or until)
            elapsed -= max(timedelta(), end - gate.started)
        return max(
            0.0,
            self.identity.options.timeout_seconds - max(0.0, elapsed.total_seconds()),
        )

    def publish_transition(self, event: Transition) -> None:
        gate = self.gate
        if (
            gate
            and gate.next_phase == event.phase
            and event.status == PhaseStatus.COMPLETED
        ):
            gate.published = True
        self.events.append(event)

    def latest_by_phase(self) -> dict[str, Transition]:
        return {event.phase: event for event in self.events}

    @classmethod
    def start(
        cls, root: Path, directory: Path, options: WorkflowOptions
    ) -> WorkflowRun:
        return cls(
            owner=directory.parent.name,
            pipeline=directory.name,
            identity=WorkflowIdentity.capture(root, directory.name, options),
        )


def save_run(root: Path, run: WorkflowRun) -> None:
    raw = run.model_dump_json()
    checksum = hashlib.sha256(raw.encode()).hexdigest()
    path = experience_db_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection:
        migrate(connection)
        _ = connection.execute(
            "INSERT INTO workflow_runs (run_id, rerun_of, body, checksum) VALUES (?, ?, ?, ?)",
            (run.run_id, run.rerun_of, raw, checksum),
        )
        _ = connection.execute(
            "INSERT INTO workflow_windows(run_id, project, owner, pipeline) VALUES (?,?,?,?)",
            (run.run_id, project_state_key(root.resolve()), run.owner, run.pipeline),
        )
        connection.commit()


def read_run(root: Path, run_id: str) -> WorkflowRun:
    path = runtime_database_location(root, RuntimeDatabase.EXPERIENCE)
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as connection:
        return stored_run(connection, run_id)


def stored_run(connection: sqlite3.Connection, run_id: str) -> WorkflowRun:
    row = connection.execute(
        "SELECT body, checksum FROM workflow_runs WHERE run_id=?", (run_id,)
    ).fetchone()
    if row is None:
        raise ValueError("Missing workflow run metadata")
    raw, checksum = row
    if not isinstance(raw, str) or hashlib.sha256(raw.encode()).hexdigest() != checksum:
        raise ValueError("Corrupt workflow run metadata")
    run = WorkflowRun.model_validate_json(raw)
    if run.run_id != run_id:
        raise ValueError("Workflow run identity mismatch")
    return run


def initialize_run(
    root: Path, directory: Path, state: dict[str, object], raw: object
) -> str | None:
    from cortex.experience.recorder import recording_enabled

    if not recording_enabled():
        return None
    options = WorkflowOptions.model_validate({} if raw is None else raw)
    existing = state.get("workflow_run_id")
    try:
        if isinstance(existing, str):
            if read_run(root, existing).identity.options != options:
                raise ValueError("Workflow options cannot change during a run")
            return existing
        if (directory / "pipeline.json").exists():
            raise ValueError("Legacy workflow has no run metadata")
        run = WorkflowRun.start(root, directory, options)
        save_run(root, run)
        return run.run_id
    except (sqlite3.Error, OSError) as exc:
        if raw is not None:
            raise ValueError("Cannot persist workflow identity") from exc
        # AI: recording is best-effort. Missing metadata must deny future resume.
        return None


def history_digest(directory: Path, count: int) -> str:
    raw = (directory / "pipeline.log").read_bytes()
    if len(raw.splitlines()) != count:
        raise ValueError("Incomplete phase history")
    return hashlib.sha256(raw).hexdigest()


def read_manifest(directory: Path) -> dict[str, object]:
    raw: object = json.loads((directory / "pipeline.json").read_bytes())
    if not isinstance(raw, dict):
        raise ValueError("Malformed workflow manifest")
    return cast(dict[str, object], raw)


def current_run(root: Path, directory: Path, state: dict[str, object]) -> WorkflowRun:
    if (directory / ".dependencies-pending").exists():
        raise ValueError("Incomplete workflow dependency update")
    run_id = state.get("workflow_run_id")
    if not isinstance(run_id, str):
        raise ValueError("Legacy run without workflow identity")
    run = read_run(root, run_id)
    if run.owner != directory.parent.name or state.get("session_id") != run.owner:
        raise ValueError("Workflow owner mismatch")
    if run.pipeline != directory.name or state.get("pipeline") != run.pipeline:
        raise ValueError("Workflow pipeline mismatch")
    return run


def record_dependencies(
    root: Path,
    directory: Path,
    run: WorkflowRun,
    dependencies: list[WorkflowDependency],
) -> None:
    """The caller holds the same publication lock as phase transitions."""
    _ = run.identity.check_sources(root, run.pipeline, directory)
    # AI: A crash between consuming a file and committing its digest must
    # survive a restart as uncertain evidence, never a successful empty load.
    pending = directory / ".dependencies-pending"
    pending.touch(exist_ok=False)
    run.identity.loaded = collect_dependencies(
        root, dependencies, directory, run.identity.loaded
    )
    _update_run(root, run)
    if read_run(root, run.run_id).identity != run.identity:
        raise ValueError("Incomplete workflow dependency update")
    pending.unlink()


def record_transition(
    root: Path,
    directory: Path,
    node_id: str,
    payload: dict[str, object],
    worker: Worker | None,
) -> None:
    from cortex.experience.recorder import warn_recording_failure

    try:
        state = read_manifest(directory)
        run = current_run(root, directory, state)
        event = transition(
            run.run_id,
            run.events,
            run.identity.options.retry_limit,
            node_id,
            payload,
            worker,
        )
        # AI: a running marker has no selection. A rerun has an authorized
        # scope but still needs the actual selected plan pinned at publication.
        if event.phase == "select" and event.status == PhaseStatus.COMPLETED:
            run.identity.bind_plan(root, payload)
        run.publish_transition(event)
        run.log_digest = history_digest(directory, len(run.events))
        run.config_digest = digest(state.get("config"))
        _update_run(root, run)
    except (sqlite3.Error, OSError, ValueError) as exc:
        # AI: a missing event disables resume. It cannot unpublish a result.
        warn_recording_failure(directory.parent.name, "transition", exc)


def _update_run(root: Path, run: WorkflowRun) -> None:
    with closing(sqlite3.connect(experience_db_path(root))) as connection:
        write_run(connection, run)
        connection.commit()


def write_run(connection: sqlite3.Connection, run: WorkflowRun) -> None:
    """Allow a checkpoint and its decision to commit in one transaction."""
    raw = run.model_dump_json()
    checksum = hashlib.sha256(raw.encode()).hexdigest()
    if (
        connection.execute(
            "UPDATE workflow_runs SET body=?, checksum=? WHERE run_id=?",
            (raw, checksum, run.run_id),
        ).rowcount
        != 1
    ):
        raise ValueError("Missing workflow run")
    _index_worker(connection, run)


def _index_worker(connection: sqlite3.Connection, run: WorkflowRun) -> None:
    active = [
        event
        for event in run.latest_by_phase().values()
        if event.status == PhaseStatus.RUNNING and event.decision == "running"
    ]
    # AI: never attribute a call to whichever concurrent attempt started last.
    worker = (
        active[0] if len(active) == 1 and active[0].host == platform.node() else None
    )
    _ = connection.execute(
        "UPDATE workflow_windows SET worker=?, step_id=?, attempt_id=? WHERE run_id=?",
        (
            worker.worker.worker_pid if worker else None,
            worker.step_id if worker else None,
            worker.attempt_id if worker else None,
            run.run_id,
        ),
    )


def close_window(root: Path, directory: Path, reason: str) -> None:
    """Seal the exact execution before its live files can be reused."""
    try:
        run_id = read_manifest(directory).get("workflow_run_id")
        if not isinstance(run_id, str):
            return
        path = runtime_database_location(root, RuntimeDatabase.EXPERIENCE)
        with closing(
            sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True)
        ) as connection:
            _ = connection.execute(
                "UPDATE workflow_windows SET ended=? WHERE run_id=? AND project=? "
                + "AND owner=? AND pipeline=? AND ended IS NULL",
                (
                    reason,
                    run_id,
                    project_state_key(root.resolve()),
                    directory.parent.name,
                    directory.name,
                ),
            )
            connection.commit()
    except (OSError, ValueError, sqlite3.Error):
        # AI: missing recording evidence cannot prevent ordinary cleanup.
        return
