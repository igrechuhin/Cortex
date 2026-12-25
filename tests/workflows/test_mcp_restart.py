"""Prove passive recovery and one continuation across two real server processes."""

from pathlib import Path

import pytest
from mcp import ClientSession
from pydantic import BaseModel, Field, TypeAdapter

from cortex.core.phase_outcomes import PhaseStatus
from cortex.experience.resume import ResumePlan
from cortex.tools.session.phase_contracts import validate_result
from cortex.tools.session.pipeline_handoff_io import EventLogEntry
from tests.helpers.runtime_protocol import call_runtime, connect_runtime

_SESSION = "workflow-interruption"
_RESULTS: dict[str, dict[str, object]] = {
    "select": {"selected_step": "Example"},
    "code": {"step_fully_complete": True, "files_changed": ["example.py"]},
    "review": {"review_outcome": "no_gaps", "gaps": []},
    "finalize": {"memory_bank_updated": True, "roadmap_entry": "removed"},
}


class _InertSteps(BaseModel):
    attempts: list[str] = Field(default_factory=list)
    effects: list[str] = Field(default_factory=list)

    def execute(self, phase: str) -> dict[str, object]:
        self.attempts.append(phase)
        if phase == "finalize" and self.attempts.count(phase) == 1:
            raise InterruptedError("disconnected before publication")
        if phase == "code":
            self.effects.append("example.py")
        if phase == "finalize":
            self.effects.append("archive example")
        data = {"status": "passed", **_RESULTS[phase]}
        assert validate_result("implement", phase, data) is PhaseStatus.COMPLETED
        return data


async def _handoff(
    session: ClientSession, operation: str, **fields: object
) -> dict[str, object]:
    result = await call_runtime(
        session, "pipeline_handoff", pipeline="implement", operation=operation, **fields
    )
    assert result["status"] == "ok", result
    return result


async def _attempt(session: ClientSession, steps: _InertSteps, phase: str) -> None:
    worker = {"create_path": "example.archive"} if phase == "finalize" else {}
    _ = await _handoff(session, "mark_running", phase=phase, data=worker)
    data = steps.execute(phase)
    _ = await _handoff(session, "write", phase=phase, data=data)


async def _events(session: ClientSession) -> list[tuple[str, str]]:
    log = await _handoff(session, "read_log")
    rows = TypeAdapter(list[EventLogEntry]).validate_python(log["entries"])
    return [(row.phase, row.operation) for row in rows]


async def _interrupt(root: Path, steps: _InertSteps) -> list[tuple[str, str]]:
    async with connect_runtime(root, _SESSION) as session:
        started = await _handoff(session, "init")
        assert started["session_id"] == _SESSION
        assert Path(str(started["pipeline_dir"])).is_relative_to(root)
        with pytest.raises(InterruptedError, match="before publication"):
            for phase in _RESULTS:
                await _attempt(session, steps, phase)
        assert steps.attempts == list(_RESULTS)
        assert steps.effects == ["example.py"]
        return await _events(session)


async def _recover(session: ClientSession) -> str:
    plan = ResumePlan.model_validate(await _handoff(session, "resume"))
    assert plan.resumable and plan.session_id == _SESSION
    assert plan.completed_phases == ["select", "code", "review"]
    assert plan.frontier_phase == "finalize" and plan.frontier_status == "running"
    assert plan.recovery_state == "interrupted"
    assert not plan.handoff_mismatch
    pending = [phase for phase in _RESULTS if phase not in plan.completed_phases]
    assert pending == [plan.frontier_phase]
    return plan.frontier_phase


@pytest.mark.integration
@pytest.mark.timeout(90)
async def test_restart_continues_only_the_interrupted_finalization(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # AI: keep non-Git runtime databases inside the fixture across both launches.
    root = tmp_path.resolve() / "example"
    root.mkdir()
    _ = (root / "pyproject.toml").write_text("# Inert workflow fixture\n")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    steps = _InertSteps()
    before = await _interrupt(root, steps)
    snapshot = steps.model_copy(deep=True)

    async with connect_runtime(root, _SESSION) as session:
        phase = await _recover(session)
        assert steps == snapshot
        assert await _events(session) == before
        await _attempt(session, steps, phase)
        after = await _events(session)
        resumed = ResumePlan.model_validate(await _handoff(session, "resume"))

    assert after == before + [("finalize", "mark_running"), ("finalize", "write")]
    assert resumed.completed_phases == list(_RESULTS)
    assert steps.attempts == [*list(_RESULTS), "finalize"]
    assert steps.effects == ["example.py", "archive example"]


async def _open_attempt(root: Path) -> dict[str, object]:
    async with connect_runtime(root, _SESSION) as session:
        start = await _handoff(
            session,
            "init",
            data={"workflow": {"timeout_seconds": 300, "retry_limit": 2}},
        )
        _ = await _handoff(
            session,
            "write",
            phase="select",
            data={"status": "complete", "selected_step": "demo"},
        )
        _ = await _handoff(
            session, "mark_running", phase="code", data={"create_path": "work.txt"}
        )
        return {"run_id": start["run_id"]}


async def _continue_once(root: Path, target: dict[str, object]) -> dict[str, object]:
    async with connect_runtime(root, _SESSION) as session:
        first = await _handoff(session, "resume", data=target)
        assert first["resumable"] and first["recovery_state"] == "interrupted"
        assert first["retry_remaining"] == 2 and first["completed_phases"] == ["select"]
        _ = await _handoff(
            session, "mark_running", phase="code", data={"create_path": "work.txt"}
        )
        return first


@pytest.mark.integration
@pytest.mark.timeout(120)
async def test_two_real_restarts_keep_deadline_and_attempt_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path.resolve() / "budget"
    root.mkdir()
    _ = (root / "pyproject.toml").write_text("# Local effect fixture\n")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    target = await _open_attempt(root)
    first = await _continue_once(root, target)

    async with connect_runtime(root, _SESSION) as session:
        second = await _handoff(session, "resume", data=target)
        assert second["resumable"] and second["run_id"] == target["run_id"]
        assert (
            second["step_id"] == first["step_id"]
            and second["attempt_id"] != first["attempt_id"]
        )
        assert second["retry_remaining"] == 1
        assert float(str(second["timeout_remaining"])) < float(
            str(first["timeout_remaining"])
        )
        observed = await _events(session)
        assert observed == [
            ("select", "write"),
            ("code", "mark_running"),
            ("code", "mark_running"),
        ]
        _ = (root / "work.txt").write_text("committed independently")
        refused = await _handoff(session, "resume", data=target)
        assert not refused["resumable"] and "already present" in str(refused["reason"])
        assert await _events(session) == observed
