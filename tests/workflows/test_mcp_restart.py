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


async def _report_loaded_inputs(session: ClientSession, run_id: str) -> None:
    worker = {"origin": "artifact", "path": "worker.js"}
    rules = {"origin": "project", "path": "rule.md", "children": [worker]}
    template = {
        "origin": "package",
        "path": "docs/guides/synapse-final-report-templates.md",
        "children": [rules],
    }
    payload = {"run_id": run_id, "dependencies": [template, rules]}
    result = await _handoff(session, "load_dependencies", data=payload)
    # BELIEF: Successful registration exposes one fingerprint per loaded file.
    entries = TypeAdapter(list[dict[str, str]]).validate_python(result["dependencies"])
    assert len(entries) == 3 and all(len(item["digest"]) == 64 for item in entries)
    assert "private contents" not in str(result)


async def _start_package_attempt(root: Path) -> tuple[str, Path]:
    async with connect_runtime(root, _SESSION) as session:
        started = await _handoff(session, "init")
        # BELIEF: The run ID and artifact directory belong to the same initialization.
        run_id = str(started["run_id"])
        artifacts = Path(str(started["pipeline_dir"])) / "artifacts"
        artifacts.mkdir()
        worker = artifacts / "worker.js"
        _ = worker.write_text("private contents")
        _ = await _handoff(
            session,
            "write",
            phase="select",
            data={"status": "complete", "selected_step": "example"},
        )
        await _report_loaded_inputs(session, run_id)
        _ = await _handoff(
            session, "mark_running", phase="code", data={"create_path": "work.txt"}
        )
        return run_id, worker


async def _deny_changed_inputs(
    session: ClientSession, run_id: str, paths: list[Path]
) -> None:
    target = {"run_id": run_id}
    before = await _events(session)
    # BELIEF: Exact resume is read-only until the host elects to continue.
    assert (await _handoff(session, "resume", data=target))["resumable"]
    for path in paths:
        contents = path.read_bytes()
        _ = path.write_text("changed")
        refused = await _handoff(session, "resume", data=target)
        assert not refused["resumable"] and "digest changed" in str(refused["reason"])
        _ = path.write_bytes(contents)
    assert (await _handoff(session, "resume", data=target))["resumable"]
    assert await _events(session) == before


@pytest.mark.integration
@pytest.mark.timeout(120)
async def test_restart_checks_host_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.helpers.plugin_sources import generated_workflow

    root = tmp_path.resolve() / "project"
    root.mkdir()
    _ = (root / "pyproject.toml").write_text("# inert project")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    package = generated_workflow(tmp_path, monkeypatch, "codex")
    rule = root / "rule.md"
    _ = rule.write_text("private contents")
    run_id, worker = await _start_package_attempt(root)
    prompts = package / "synapse/prompts"
    _ = (prompts / "do.md").write_text("unused sibling")
    template = package / "docs/guides/synapse-final-report-templates.md"

    async with connect_runtime(root, _SESSION) as session:
        await _deny_changed_inputs(
            session, run_id, [prompts / "do-loop.md", template, rule, worker]
        )
    _ = package.rename(tmp_path / "retired")
    async with connect_runtime(root, _SESSION) as session:
        target = {"run_id": run_id}
        history = await _handoff(session, "timeline", data=target)
        refused = await _handoff(session, "resume", data=target)

    # BELIEF: Recorded attempts remain available without the original installation.
    assert history["run_id"] == run_id and history["attempts"]
    assert not refused["resumable"] and "package missing" in str(refused["reason"])
    assert not (root / "work.txt").exists()


@pytest.mark.integration
@pytest.mark.timeout(90)
async def test_source_prompt_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path.resolve() / "source"
    root.mkdir()
    _ = (root / "pyproject.toml").write_text("# inert project")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("CORTEX_WORKFLOW_ROOT", str(root))
    prompt = root / "do.md"
    _ = prompt.write_text("selected")
    _ = (root / "do.wf.js").write_text("unused")

    async with connect_runtime(root, _SESSION) as session:
        started = await _handoff(
            session, "init", data={"workflow": {"entry": "source"}}
        )
        _ = await _handoff(
            session,
            "write",
            phase="select",
            data={"status": "complete", "selected_step": "example"},
        )
    _ = (root / "do.wf.js").write_text("changed unused script")
    async with connect_runtime(root, _SESSION) as session:
        # BELIEF: Exact resume uses the execution ID returned before restart.
        await _deny_changed_inputs(session, str(started["run_id"]), [prompt])
