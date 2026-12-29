"""Read suspended workflow ownership for Do without changing dependency state."""

import sqlite3
from contextlib import closing
from pathlib import Path

from cortex.core.phase_outcomes import PhaseStatus
from cortex.core.runtime_state import RuntimeDatabase, runtime_database_location
from cortex.core.runtime_state_git import project_state_key
from cortex.experience.decision_store import stored_decision
from cortex.experience.timeline_store import open_history
from cortex.experience.workflow_history import stored_run
from cortex.experience.workflow_identity import digest


def _waiting_plan(
    db: sqlite3.Connection, project: str, run_id: str, plans: Path
) -> Path | None:
    run = stored_run(db, run_id)
    gate = run.gate
    if not gate or gate.state != PhaseStatus.WAITING:
        return None
    # AI: A standalone review or an unrelated workflow cannot park a plan.
    saved = stored_decision(db, gate.request_id)
    if (
        not saved
        or saved[0].project != project
        or saved[0].fingerprint() != gate.request_digest
        or saved[0].workflow_binding != gate.route.binding()
    ):
        raise ValueError("Inconsistent review checkpoint")
    if run.identity.plan:
        return Path(run.identity.plan.location)
    scope = gate.subject.scope
    if scope.startswith("plan:") and run.identity.scope_digest == digest(scope):
        return plans / (scope.removeprefix("plan:") + ".md")
    return None


def waiting_locations(root: Path, plans: Path) -> set[Path]:
    """A workflow stays suspended after submission until its handler runs."""
    if not runtime_database_location(root, RuntimeDatabase.EXPERIENCE).exists():
        return set()
    project = project_state_key(root.resolve())
    with closing(open_history(root)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='workflow_windows'"
        ).fetchone():
            return set()
        runs = db.execute(
            "SELECT run_id FROM workflow_windows "
            + "WHERE project=? AND pipeline='implement' AND ended IS NULL",
            (project,),
        )
        return {
            path
            for (run_id,) in runs
            if (path := _waiting_plan(db, project, run_id, plans)) is not None
        }
