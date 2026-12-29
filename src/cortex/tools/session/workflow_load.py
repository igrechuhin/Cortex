"""Register host-observed inputs before a phase uses them."""

import json
import sqlite3
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from cortex.experience.workflow_dependencies import WorkflowDependency
from cortex.experience.workflow_history import (
    current_run,
    read_manifest,
    record_dependencies,
)
from cortex.experience.workflow_recovery import guard_workflow

from .pipeline_handoff_lock import PipelineClaimLockTimeout, pipeline_claim_lock
from .pipeline_handoff_publication import publication_directory


class DependencyBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    run_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    dependencies: list[WorkflowDependency] = Field(min_length=1, max_length=128)


def op_load_dependencies(root: Path, pipeline: str, data: str | None) -> str:
    """Require current ownership. Registering a read cannot adopt a run."""
    directory = publication_directory(root, pipeline)
    try:
        if directory is None or not directory.is_dir():
            raise ValueError("No current workflow")
        batch = DependencyBatch.model_validate_json(data or "{}")
        with pipeline_claim_lock(directory.with_name(f".{pipeline}-publication")):
            guard_workflow(root, directory)
            run = current_run(root, directory, read_manifest(directory))
            if batch.run_id != run.run_id:
                raise ValueError("Workflow run identity mismatch")
            record_dependencies(root, directory, run, batch.dependencies)
            return json.dumps(
                {
                    "status": "ok",
                    "run_id": run.run_id,
                    "dependencies": [
                        {
                            "origin": item.origin,
                            "path": item.location,
                            "digest": item.digest,
                        }
                        for item in run.identity.loaded or []
                    ],
                }
            )
    except (OSError, ValueError, sqlite3.Error, PipelineClaimLockTimeout) as exc:
        return json.dumps({"status": "error", "error": str(exc)})
