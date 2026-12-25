"""Use real recovery, SwiftPM impact and test receipt decisions on fixed inputs."""

import json
from pathlib import Path
from typing import cast
from unittest.mock import patch

import pytest

from cortex.core.usage_context import set_current_project_root
from cortex.tools.execution.pre_commit_test_gate_context import GateUse
from cortex.tools.execution.swift_test_impact import analyze_swift_test_impact
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from cortex.tools.session.timeline_projection import Timeline
from tests.unit.test_final_gate_swift_test_reuse import GateFixture


def _manifest() -> bytes:
    common: dict[str, list[str]] = {"dependencies": [], "exclude": [], "resources": []}
    targets: list[dict[str, object]] = [
        {**common, "name": "Core", "type": "regular"},
        {**common, "name": "OtherTests", "type": "test"},
        {
            **common,
            "name": "CoreTests",
            "type": "test",
            "dependencies": [{"target": ["Core", None]}],
        },
    ]
    return json.dumps({"targets": targets, "dependencies": []}).encode()


def _impact(root: Path, path: str) -> str:
    change = f":100644 100644 abcd 1234 M\0{path}\0".encode()
    # AI: Feed the production selector a raw Git diff and a SwiftPM manifest.
    # Neither the manifest nor Git should execute during the walkthrough.
    with patch("subprocess.check_output", side_effect=[change, _manifest()]) as probe:
        result = analyze_swift_test_impact(root, None, base="fixture")
    assert probe.call_args_list[0].args[0][0] == "git"
    if result.proposed_test_targets:
        assert probe.call_args_list[1].args[0][-1] == "dump-package"
        return f"scope={result.scope} targets={','.join(result.proposed_test_targets)}"
    assert probe.call_count == 1
    return f"scope={result.scope} reason={result.reason}"


def _reuse(root: Path) -> str:
    with pytest.MonkeyPatch.context() as scope:
        fixture = GateFixture(root, scope)
        with patch("subprocess.check_output", return_value=b"false") as git:
            initial = fixture.run(GateUse.PHASE_A)
            final = fixture.run(GateUse.FINAL)
            assert all(
                call.args[0][-1] == "--is-inside-work-tree"
                for call in git.call_args_list
            )
        assert initial["success"] and final["success"], (initial, final)
        assert fixture.tests_started == 1 and fixture.non_test_checks == 2
        evidence = cast(dict[str, object], final["reused_test_evidence"])
        assert evidence["coverage"] == 0.92
        source = evidence["source_job_id"]
        return f"source={source} final_tests={evidence['tests_executed_in_final']}"


def swift_examples(root: Path) -> dict[str, str]:
    project = root / "swift"
    project.mkdir()
    set_current_project_root(project)
    (project / "Package.swift").touch()
    source = "Sources/Core/Core.swift"
    return {
        source: _impact(project, source),
        "Phase A and final with unchanged inputs": _reuse(project),
        "Package.swift": _impact(project, "Package.swift"),
    }


async def _request(
    operation: str, data: object, phase: str | None = None
) -> dict[str, object]:
    raw = await pipeline_handoff(
        operation=operation, pipeline="implement", data=data, phase=phase
    )
    return cast(dict[str, object], json.loads(raw))


async def _interrupt(project: Path) -> dict[str, str]:
    project.mkdir()
    set_current_project_root(project)
    started = await _request("init", {"workflow": {"retry_limit": 2}})
    assert started["status"] == "ok", started
    result = {"status": "passed", "selected_step": "Example", "scope": "original"}
    assert (await _request("write", result, "select"))["status"] == "ok"
    marker = {"create_path": "example.py"}
    assert (await _request("mark_running", marker, "code"))["status"] == "ok"
    return {"run_id": str(started["run_id"])}


def _command(operation: str, data: str = "target") -> str:
    return (
        f'pipeline_handoff(operation="{operation}", pipeline="implement", data={data})'
    )


async def _restart(project: Path) -> str:
    target = await _interrupt(project)
    grant = {**target, "scope": "new", "approval_id": "grant"}
    policy = {
        **grant,
        "project_root": str(project),
        "pipeline": "implement",
        "expires_at": "2100-01-01T00:00:00Z",
    }
    with patch("cortex.tools.session.workflow_rerun.read_administrator_policy") as read:
        read.return_value = b"[]"
        assert (await _request("rerun", grant))["status"] == "error"
        read.return_value = json.dumps([policy]).encode()
        fresh = await _request("rerun", grant)
    assert fresh["status"] == "ok" and fresh["run_id"] != target["run_id"]
    state = await _request("read", None)
    assert state["phases"] == {}
    return "new_run=yes phases=0"


async def recovery_examples(root: Path) -> dict[str, str]:
    project = root / "recovery"
    target = await _interrupt(project)
    with patch("cortex.experience.workflow_attempt.worker_alive", return_value=False):
        page = Timeline.model_validate(await _request("timeline", target))
        inspected = await _request("inspect", target)
        assert "resumable" not in inspected
        resume = await _request("resume", target)
        assert resume["resumable"] and resume["run_id"] == target["run_id"], resume
        assert resume["completed_phases"] == ["select"]
        assert not (project / "example.py").exists()
        fresh = await _restart(root / "rerun")
    return {
        _command("timeline"): " ".join(
            f"{row.phase}={row.status}" for row in page.attempts
        ),
        _command("inspect"): f"state={inspected['recovery_state']}",
        _command("resume"): f"same_run=yes retries={resume['retry_remaining']}",
        _command("rerun", "grant"): fresh,
    }
