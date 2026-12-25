"""Exercise continuation and passive inspection through the public dispatcher."""

import json
import os
import sqlite3
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import pytest

from cortex.core.runtime_state import experience_db_path
from cortex.experience.recorder import record_phase_event
from cortex.experience.resume import build_resume_plan
from cortex.experience.workflow_history import read_run
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from tests.tools.pipeline_handoff_test_support import (
    patch_pipeline_handoff_project_root,
)

_ENV = "CORTEX_PIPELINE_SESSION_ID"
_MARKER = {"create_path": "done.txt"}


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(_ENV, "original")
    monkeypatch.setenv("CORTEX_EXPERIENCE_RECORDING", "1")
    patch_pipeline_handoff_project_root(monkeypatch, tmp_path)


async def _call(
    operation: str,
    data: object = None,
    phase: str | None = None,
    pipeline: str = "implement",
) -> dict[str, object]:
    raw = await pipeline_handoff(
        operation=operation, pipeline=pipeline, data=data, phase=phase
    )
    return cast(dict[str, object], json.loads(raw))


async def _start(**settings: object) -> dict[str, object]:
    started = await _call("init", {"workflow": settings})
    assert started["status"] == "ok", started
    assert (
        await _call(
            "write",
            {"status": "passed", "selected_step": "demo", "scope": "original"},
            "select",
        )
    )["status"] == "ok"
    return started


def _directory(started: dict[str, object]) -> Path:
    return Path(str(started["pipeline_dir"]))


def _stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    def stopped(pid: int, host: str) -> bool:
        return False

    monkeypatch.setattr("cortex.experience.workflow_attempt.worker_alive", stopped)


def _snapshot(directory: Path) -> list[bytes]:
    registry = directory.parent.parent / ".pipeline-runs.json"
    return [
        path.read_bytes()
        for path in [registry, directory / "pipeline.json", directory / "pipeline.log"]
    ]


async def test_interrupted_inspection_does_not_claim_or_execute(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = await _start(retry_limit=2)
    target = {"run_id": started["run_id"]}
    _ = await _call("mark_running", _MARKER, "code")
    active = await _call("resume", target)
    assert active["recovery_state"] == "running" and not active["resumable"]
    _stopped(monkeypatch)
    monkeypatch.delenv(_ENV)
    directory = _directory(started)
    before = _snapshot(directory)

    inspected = await _call("inspect", target)
    assert inspected["recovery_state"] == "interrupted"
    assert _ENV not in os.environ
    assert _snapshot(directory) == before
    assert "resumable" not in inspected
    assert (await _call("inspect", target, pipeline="fix"))["status"] == "error"
    assert (await _call("inspect"))["status"] == "error"

    verified = await _call("resume", target)
    assert verified["resumable"] and verified["run_id"] == target["run_id"]
    assert verified["completed_phases"] == ["select"]
    assert verified["retry_remaining"] == 2
    assert os.environ[_ENV] == "original"
    assert (
        read_run(tmp_path, str(target["run_id"])).events[-1].attempt_id
        == verified["attempt_id"]
    )


@pytest.mark.parametrize(
    "field",
    ["pipeline.log", "select-result.json", "pipeline.json", "config", "store", "node"],
)
async def test_corrupt_evidence_cannot_skip_work(tmp_path: Path, field: str) -> None:
    start = await _start()
    directory = _directory(start)
    if field == "store":
        with closing(sqlite3.connect(experience_db_path(tmp_path))) as connection:
            _ = connection.execute("UPDATE workflow_runs SET checksum='invalid'")
            connection.commit()
    elif field == "node":
        _ = record_phase_event(tmp_path, "original", "implement", "review", "completed")
    elif field == "config":
        state = json.loads((directory / "pipeline.json").read_text())
        state["config"] = {"test_timeout": 1234}
        _ = (directory / "pipeline.json").write_text(json.dumps(state))
    else:
        _ = (directory / field).write_text("{}")

    result = await _call("resume")

    assert result["resumable"] is False
    assert result["completed_phases"] == []
    assert result["reason"]


async def test_unproven_or_already_applied_effect_refuses_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ = await _start()
    _ = await _call("mark_running", None, "code")
    _stopped(monkeypatch)
    assert "Unresolved effect" in str((await _call("resume"))["reason"])
    _ = await _call("clear")
    _ = await _start()
    _ = await _call("mark_running", _MARKER, "code")
    _ = (tmp_path / "done.txt").write_text("already applied")
    plan = await _call("resume")
    assert "already present" in str(plan["reason"])
    assert not plan["resumable"]
    assert (await _call("mark_running", _MARKER, "code"))["status"] == "uncertain"
    assert (tmp_path / "done.txt").read_text() == "already applied"


async def test_attempt_budget_survives_two_restarts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    start = await _start(retry_limit=1, timeout_seconds=90)
    data = {"run_id": start["run_id"]}
    _ = await _call("mark_running", _MARKER, "code")
    _stopped(monkeypatch)
    first = await _call("resume", data)
    assert first["resumable"] and first["retry_remaining"] == 1
    assert "differs" in str(
        await _call("mark_running", {"create_path": "other"}, "code")
    )
    assert (await _call("mark_running", _MARKER, "code"))["status"] == "ok"
    again = await _call("resume", data)
    assert not again["resumable"] and "exhausted" in str(again["reason"])
    assert (
        first["step_id"] == again["step_id"]
        and first["attempt_id"] != again["attempt_id"]
    )
    assert (
        0
        < float(str(again["timeout_remaining"]))
        <= float(str(first["timeout_remaining"]))
        <= 90
    )
    assert "exhausted" in str(await _call("mark_running", _MARKER, "code"))
    future = datetime.now(UTC) + timedelta(seconds=100)
    expired = build_resume_plan(tmp_path, "original", "implement", now=future)
    assert not expired.resumable and "timeout expired" in expired.reason


async def test_prompt_or_target_drift_prevents_adoption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CORTEX_WORKFLOW_ROOT", str(tmp_path))
    script = tmp_path / "do.wf.js"
    prompt = tmp_path / "do.md"
    for location in (script, prompt):
        _ = location.write_text("body")
    started = await _start()
    request = {"run_id": started["run_id"]}
    for location in (script, prompt):
        _ = location.write_text("different")
        plan = await _call("resume", request)
        assert not plan["resumable"] and "digest changed" in str(plan["reason"])
        _ = location.write_text("body")
    other = tmp_path / "other.md"
    _ = other.write_text("body")
    prompt.unlink()
    prompt.symlink_to(other)
    assert "target changed" in str((await _call("resume"))["reason"])
    prompt.unlink()
    assert not (await _call("resume", request))["resumable"]
    assert (await _call("inspect", request))["observed_phases"] == {
        "select": "completed"
    }


async def test_changed_plan_or_candidate_blocks_skip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / ".cortex" / "plans" / "plan.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text("original")
    _ = await _call(
        "write",
        {
            "status": "passed",
            "selected_step": "scope",
            "plan_file": ".cortex/plans/plan.md",
        },
        "select",
    )
    assert (await _call("resume"))["resumable"]
    _ = path.write_text("different")
    assert "Selected plan changed" in str((await _call("resume"))["reason"])

    _ = await _call("init", pipeline="commit")
    _ = await _call(
        "write", {"status": "passed", "snapshot_ref": "proof"}, "preflight", "commit"
    )
    assert (await _call("resume", pipeline="commit"))["resumable"]

    def changed(root: Path, pipeline: str) -> str:
        return "different"

    monkeypatch.setattr("cortex.experience.workflow_identity._candidate", changed)
    assert "candidate changed" in str(
        (await _call("resume", pipeline="commit"))["reason"]
    )


async def test_ordered_effect_requires_receipt_reconciliation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _ = await _call("mark_running", _MARKER, "final-gate", "commit")
    _stopped(monkeypatch)
    result = await _call("resume", pipeline="commit")
    assert not result["resumable"] and "ordered commit receipt" in str(result["reason"])


async def test_exact_resume_rejects_wrong_run_or_pipeline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = await _start()
    target = {"run_id": original["run_id"]}
    assert not (await _call("resume", {"session_id": "unknown"}))["resumable"]
    assert not (await _call("resume", target, pipeline="fix"))["resumable"]

    def occupied(root: Path) -> frozenset[str]:
        return frozenset({"original"})

    with monkeypatch.context() as scope:
        scope.setattr(
            "cortex.tools.session.pipeline_handoff_resume.live_sibling_owner_ids",
            occupied,
        )
        assert not (await _call("resume", target))["resumable"]
    _ = await _call("clear")
    assert not (await _call("resume", target))["resumable"]
    _ = await _start()
    assert not (await _call("resume", target))["resumable"]


async def test_rerun_requires_new_scope_and_independent_grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    start = await _start()
    old = _directory(start) / "pipeline.json"
    before = old.read_bytes()
    request: dict[str, object] = {
        "run_id": start["run_id"],
        "scope": "new",
        "approval_id": "grant",
    }
    assert (await _call("rerun", {"run_id": start["run_id"]}))["status"] == "error"
    assert (await _call("rerun", {**request, "authorized": True}))["status"] == "error"
    assert "New scope" in str(await _call("rerun", {**request, "scope": "original"}))
    assert (await _call("rerun", request))["status"] == "error"
    _grant(tmp_path, monkeypatch, request)
    assert "mismatched" in str(await _call("rerun", {**request, "scope": "changed"}))
    assert "matching" in str(await _call("rerun", {**request, "approval_id": "other"}))
    fresh = await _call("rerun", request)
    assert fresh["status"] == "ok", fresh
    assert fresh["run_id"] != start["run_id"] and fresh["session_id"] != "original"
    assert (await _call("init"))["run_id"] == fresh["run_id"]
    state = await _call("read")
    assert state["phases"] == {} and "approval_id" not in state
    assert old.read_bytes() == before
    assert "already used" in str(await _call("rerun", request))


def _grant(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: dict[str, object]
) -> None:
    approval = {
        **request,
        "project_root": str(tmp_path.resolve()),
        "pipeline": "implement",
        "expires_at": "2100-01-01T00:00:00Z",
    }

    def grants(path: Path) -> bytes:
        return json.dumps([approval]).encode()

    monkeypatch.setattr(
        "cortex.tools.session.workflow_rerun.read_administrator_policy", grants
    )


@pytest.mark.parametrize("key", ["workflow_run_id", "pipeline", "session_id", "phases"])
async def test_manifest_mismatch_does_not_skip(key: str) -> None:
    directory = _directory(await _start())
    path = directory / "pipeline.json"
    state = json.loads(path.read_bytes())
    del state[key]
    _ = path.write_text(json.dumps(state))
    plan = await _call("resume")
    assert not plan["resumable"] and plan["completed_phases"] == []


async def test_completed_output_is_not_retried() -> None:
    started = await _start()
    _ = await _call("mark_running", _MARKER, "code")
    _ = await _call(
        "write",
        {"status": "passed", "step_fully_complete": True, "files_changed": ["demo"]},
        "code",
    )
    plan = await _call("resume", {"run_id": started["run_id"]})
    assert plan["completed_phases"] == ["select", "code"]
    assert "Completed effect" in str(await _call("mark_running", _MARKER, "code"))
    assert (await _call("inspect", {"operation": "clear"}))["status"] == "error"
    assert (await _call("init"))["run_id"] == started["run_id"]


async def test_prior_worker_or_truncated_history_remains_unresolved() -> None:
    start = await _start()
    _ = await _call("mark_running", None, "code")
    _ = await _call(
        "write",
        {"status": "complete", "review_outcome": "no_gaps", "gaps": []},
        "review",
    )
    assert "Unresolved earlier worker" in str((await _call("resume"))["reason"])
    _ = (_directory(start) / "pipeline.log").write_text("")
    assert "Incomplete" in str((await _call("resume"))["reason"])


async def test_marking_selection_running_still_pins_plan(tmp_path: Path) -> None:
    path = tmp_path / ".cortex" / "plans" / "original.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text("initial")
    started = await _call("init")
    _ = await _call("mark_running", None, "select")
    data = {
        "status": "passed",
        "selected_step": "original",
        "plan_file": ".cortex/plans/original.md",
    }

    assert (await _call("write", data, "select"))["status"] == "ok"
    target = {"run_id": started["run_id"]}
    assert (await _call("resume", target))["resumable"]
    _ = path.write_text("different")
    result = await _call("resume", target)

    assert not result["resumable"]
    assert result["completed_phases"] == []
    assert "Selected plan changed" in str(result["reason"])


async def test_rerun_pins_authorized_scope_and_selected_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    start = await _start()
    request = {"run_id": start["run_id"], "scope": "new", "approval_id": "grant"}
    _grant(tmp_path, monkeypatch, request)
    fresh = await _call("rerun", request)
    path = tmp_path / ".cortex" / "plans" / "new.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text("initial")
    data = {
        "status": "complete",
        "selected_step": "demo",
        "plan_file": ".cortex/plans/new.md",
    }

    refused = await _call("write", {**data, "scope": "other"}, "select")
    assert "differs from workflow scope" in str(refused)
    assert (await _call("read"))["phases"] == {}
    accepted = await _call("write", {**data, "scope": "new"}, "select")
    assert accepted["status"] == "ok"
    target = {"run_id": fresh["run_id"]}
    assert (await _call("resume", target))["resumable"]
    _ = path.write_text("changed")

    assert "Selected plan changed" in str((await _call("resume", target))["reason"])


async def test_inspect_deferred_outcome_without_completion() -> None:
    start = await _call("init", pipeline="fix")
    _ = await _call("write", {"status": "skipped"}, "coverage", "fix")
    target = {"run_id": start["run_id"]}

    inspected = await _call("inspect", target, pipeline="fix")
    plan = await _call("resume", target, pipeline="fix")

    assert inspected["observed_phases"] == {"coverage": "pending"}
    assert plan["recovery_state"] == "pending"
    assert plan["completed_phases"] == []


async def test_unavailable_configured_workflow_cannot_start(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CORTEX_WORKFLOW_ROOT", str(tmp_path))

    result = await _call("init")

    assert result["status"] == "error"
    assert "Configured workflow source missing" in str(result["error"])


async def test_retry_of_failed_output_keeps_its_original_target(tmp_path: Path) -> None:
    _ = await _start()
    _ = await _call("mark_running", _MARKER, "code")
    _ = (tmp_path / "done.txt").write_text("applied before crash")
    _ = await _call("write", {"status": "failed"}, "code")

    other = await _call("mark_running", {"create_path": "elsewhere"}, "code")
    original = await _call("mark_running", _MARKER, "code")

    assert "differs" in str(other)
    assert "already present" in str(original)
    assert not (tmp_path / "elsewhere").exists()
