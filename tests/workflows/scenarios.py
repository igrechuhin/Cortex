"""Run the shipped JavaScript with an exact script of inert boundary calls."""

import json
import shutil
import subprocess
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, Field

from tests.integration.conftest import synapse_path

PROMPTS = synapse_path() / "prompts"


class Workflow(StrEnum):
    DO = "do"
    FIX = "fix"
    COMMIT = "commit"


class Request(BaseModel):
    prompt: str = Field(min_length=1)
    agent_type: str | None = None


class Call(Request):
    phase: str
    reply: dict[str, object] | None = None
    interrupt: str | None = None
    probe: bool = False


class Trace(BaseModel):
    requests: list[Request]
    phases: list[str]
    result: dict[str, object] | None
    interrupted: str | None
    faults: list[str]
    artifacts: dict[str, str]

    @property
    def outcome(self) -> dict[str, object]:
        assert self.result is not None, self.interrupted
        return self.result


def _execute(
    workflow: Workflow, calls: tuple[Call, ...], initial: dict[str, str]
) -> Trace:
    node = shutil.which("node")
    assert node, "Node is required to execute the published workflow scenarios"
    scenario = {
        "source": (PROMPTS / f"{workflow}.wf.js").read_text(encoding="utf-8"),
        "calls": [call.model_dump() for call in calls],
        "initial": initial,
    }
    result = subprocess.run(
        [node, str(Path(__file__).with_name("runner.cjs"))],
        input=json.dumps(scenario),
        check=False,
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    return Trace.model_validate_json(result.stdout)


def run_workflow(
    workflow: Workflow,
    *calls: Call,
    initial: dict[str, str] | None = None,
    expected: dict[str, str] | None = None,
    interruption: str | None = None,
    phases: list[str] | None = None,
) -> Trace:
    """Require exact phases, calls, terminal state and synthetic file contents."""
    trace = _execute(workflow, calls, initial or {})
    assert not trace.faults, trace.faults
    assert trace.interrupted == interruption, trace
    assert (trace.result is None) == (interruption is not None)
    if phases is None:
        phases = [call.phase for call in calls if not call.probe]
    assert trace.phases == phases
    assert trace.artifacts == (expected or {}), "unexpected fixture artifacts"
    return trace
