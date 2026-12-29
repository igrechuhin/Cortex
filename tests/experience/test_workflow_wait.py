"""Public handoff suspension and checkpoint safety."""

import json
import sqlite3
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest
from fastmcp.server.auth.auth import AccessToken

from cortex.experience import decision_authority as authority
from cortex.experience.decision_store import decision_transaction
from cortex.experience.resume import build_resume_plan
from cortex.experience.workflow_history import read_run, write_run
from cortex.tools.execution.pre_commit_workspace import idle_workspace
from cortex.tools.session import workflow_decision
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from tests.tools.pipeline_handoff_test_support import (
    patch_pipeline_handoff_project_root,
)

EXPIRY = "2099-05-05T00:00:00Z"
WAITING = "waiting_for_decision"


async def call(
    operation: str,
    data: object = None,
    phase: str | None = None,
    pipeline: str = "implement",
) -> dict[str, object]:
    result = await pipeline_handoff(
        operation=operation, pipeline=pipeline, data=data, phase=phase
    )
    return cast(dict[str, object], json.loads(result))


async def start_wait(**settings: object) -> dict[str, object]:
    started = await call("init", {"workflow": settings})
    result = await call(
        "write", {"status": "passed", "selected_step": "example"}, "select"
    )
    assert result["status"] == "ok", result
    return {
        "command": "wait",
        "run_id": started["run_id"],
        "action": "review",
        "scope": "example",
        "approve_phase": "review",
        "revision_phase": "code",
        "inputs": {"expires_at": EXPIRY, "materials": ["material"]},
    }


@pytest.fixture(autouse=True)
def isolated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CORTEX_PIPELINE_SESSION_ID", "decision")
    monkeypatch.setenv("CORTEX_EXPERIENCE_RECORDING", "1")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    patch_pipeline_handoff_project_root(monkeypatch, tmp_path.resolve())
    monkeypatch.setattr(
        "cortex.tools.session.workflow_preview.resolve_project_root_passively",
        AsyncMock(return_value=tmp_path.resolve()),
    )


async def test_wait_survives_long_idle_period(tmp_path: Path) -> None:
    request = await start_wait(timeout_seconds=90, retry_limit=1)
    waiting = await call("decision", request)
    run = read_run(tmp_path, str(request["run_id"]))
    gate = run.gate
    assert gate and gate.request_id == waiting["request_id"]
    later = gate.started + timedelta(days=60)

    plan = build_resume_plan(tmp_path, run.owner, run.pipeline, now=later)

    assert plan.run_id == run.run_id and not plan.resumable
    assert plan.recovery_state == WAITING and plan.retry_remaining == 1
    assert plan.timeout_remaining == run.remaining_seconds(gate.started)
    assert plan.timeout_remaining and plan.timeout_remaining > 0
    with idle_workspace(tmp_path):
        assert (await call("init"))["status"] == "error"
        assert (await call("write_task", {}, "code"))["status"] == "error"
        assert (await call("status"))["gate"] == gate.projection()


async def test_cannot_suspend_a_live_workspace_lease(tmp_path: Path) -> None:
    request = await start_wait()

    with idle_workspace(tmp_path):
        assert (await call("decision", request))["status"] == "error"

    assert (await call("decision", request))["state"] == WAITING


async def test_wait_and_passive_views(tmp_path: Path) -> None:
    request = await start_wait()
    target = {"run_id": request["run_id"]}
    preview = await call("preview", {"wait": request})
    assert preview.get("would_wait"), preview
    key = str(request["run_id"])
    assert not read_run(tmp_path, key).gates

    waiting = await call("decision", request)
    assert waiting["state"] == WAITING, waiting
    assert (await call("decision", request))["status"] == "error"
    observed = await call("inspect", target)
    assert observed["recovery_state"] == WAITING
    saved = read_run(tmp_path, key).gate
    assert saved and waiting["request_id"] == saved.request_id
    assert (await call("timeline", target))["blocker"] == WAITING
    assert not (await call("resume", target))["resumable"]
    assert (await call("write", {"status": "completed"}, "code"))["status"] != "ok"
    assert (await call("mark_running", {}, "code"))["status"] != "ok"
    assert (await call("clear"))["status"] != "ok"
    assert observed == await call("inspect", target)


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("revision_phase", "review"),
        ("run_id", "a" * 32),
        ("scope", "wrong"),
        ("approve_phase", "select"),
        ("revision_phase", "absent"),
        ("parent_phase", "select"),
        ("parent_run_id", "b" * 32),
        ("approval", "yes"),
        ("action", " "),
    ],
)
async def test_refuse_invalid_wait(key: str, value: str, tmp_path: Path) -> None:
    request = await start_wait()

    denied = await call("decision", {**request, key: value})

    assert denied["status"] == "error"
    assert not read_run(tmp_path, str(request["run_id"])).gates


@pytest.mark.parametrize("state", [WAITING, "revision_requested", "rejected"])
async def test_reserved_outcomes(state: str) -> None:
    _ = await start_wait()
    assert (await call("write", {"status": state}, "code"))["status"] == "error"
    result = await call("contract", phase="code")
    assert state in cast(list[str], result["decision_only"])


def continuation(
    wait: dict[str, object], answer: dict[str, object], command: str = "continue"
) -> dict[str, object]:
    return {
        "command": command,
        "run_id": wait["run_id"],
        "request_id": answer["request_id"],
    }


async def attest(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    answer: dict[str, object],
    verdict: str = "approve",
    **extras: object,
) -> dict[str, object]:
    row = {
        "project_root": str(tmp_path.resolve()),
        "request_id": answer["request_id"],
        "request_digest": answer["request_digest"],
        "responder": "reviewer",
        "kind": "operator",
        "verdict": verdict,
        "expires_at": EXPIRY,
        **extras,
    }

    def read_fixture(_path: Path) -> bytes:
        return json.dumps([row]).encode()

    monkeypatch.setattr(authority, "read_administrator_policy", read_fixture)
    command = {"subject": answer["subject"], "request_id": answer["request_id"]}
    result = await call("decision", {"command": "submit", **command})
    assert result["state"] == "answered", result
    for action in ("consume", "refresh", "feedback"):
        assert (await call("decision", {"command": action, **command}))[
            "status"
        ] == "error"
    return row


async def test_approval_continues_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    wait = await start_wait()
    answer = await call("decision", wait)
    command = continuation(wait, answer)
    assert not (await call("decision", command))["dispatched"]
    _ = await attest(monkeypatch, tmp_path, answer)
    monkeypatch.delenv("CORTEX_PIPELINE_SESSION_ID", raising=False)

    first = await call("decision", command)
    again = await call("decision", command)

    assert first.get("dispatched") and first["next_phase"] == "review", first
    assert not again["dispatched"]
    assert (await call("write", {"status": "failed"}, "code"))["status"] != "ok"
    assert (await call("write", {"status": "failed"}, "select"))["status"] != "ok"
    payload = {"status": "passed", "review_outcome": "no_gaps"}
    assert (await call("write", payload, "review"))["status"] == "ok"
    assert (await call("write", payload, "review"))["status"] != "ok"
    assert not (await call("decision", command))["dispatched"]
    run = read_run(tmp_path, str(wait["run_id"]))
    assert [event.phase for event in run.events] == ["select", "review"]


@pytest.mark.parametrize("drift", ["revoke", "expire", "material", "source", "scope"])
async def test_continuation_revalidates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, drift: str
) -> None:
    _ = (tmp_path / "source").write_text("same")
    wait = await start_wait(sources=["source"])
    answer = await call("decision", wait)
    command = continuation(wait, answer)
    row = await attest(monkeypatch, tmp_path, answer)
    if drift == "revoke":
        row.clear()
    elif drift == "expire":
        row["expires_at"] = "2021-01-01T00:00:00Z"
    elif drift == "scope":
        command["scope"] = "wrong"
    else:
        _ = (tmp_path / drift).write_text("changed")

    refused = await call("decision", command)

    assert refused["status"] == "error", refused
    run = read_run(tmp_path, str(wait["run_id"]))
    assert run.gate and run.gate.state == WAITING and not run.gate.receipt


async def test_refresh_preserves_round(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    wait = await start_wait()
    answer = await call("decision", wait)
    _ = await attest(monkeypatch, tmp_path, answer)
    _ = (tmp_path / "material").write_text("change")
    old = continuation(wait, answer)
    assert (await call("decision", old))["status"] == "error"

    new = await call("decision", continuation(wait, answer, "replace"))

    assert new["round"] == 1 and new["request_id"] != answer["request_id"]
    assert (await call("decision", old))["status"] == "error"
    assert not (await call("decision", continuation(wait, new)))["dispatched"]


def _decision_token(reader: list[str]) -> AccessToken:
    return AccessToken(
        token="fixture",
        client_id=reader[0],
        claims={"iss": reader[1]},
        subject=reader[2],
        scopes=["cortex:decisions:feedback"],
    )


async def test_revision_once(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    wait = await start_wait()
    answer = await call("decision", wait)
    reader = ["client", "issuer", "editor"]
    _ = await attest(
        monkeypatch,
        tmp_path,
        answer,
        "revise",
        feedback="private sentinel",
        feedback_reader=reader,
    )
    token = _decision_token(reader)
    command = continuation(wait, answer)
    assert (await call("decision", command))["status"] == "error"
    monkeypatch.setattr(authority, "get_access_token", lambda: token)

    begun = await call("decision", command)

    assert (
        begun["feedback"] == "private sentinel"
        and begun["state"] == "revision_requested"
    )
    assert "feedback" not in (await call("decision", command))
    assert "private sentinel" not in str(
        await call("timeline", {"run_id": wait["run_id"]})
    )
    await _complete_revision(wait, answer)


async def _complete_revision(
    wait: dict[str, object], answer: dict[str, object]
) -> None:
    resubmit = continuation(wait, answer, "resubmit")
    assert (await call("decision", resubmit))["status"] == "error"
    result = {
        "status": "passed",
        "files_changed": ["example"],
        "step_fully_complete": True,
    }
    assert (await call("write", result, "code"))["status"] == "ok"
    assert (await call("write", result, "code"))["status"] != "ok"
    assert (await call("write", {"status": "failed"}, "review"))["status"] != "ok"
    next_round = await call("decision", resubmit)
    assert next_round["request_id"] != answer["request_id"] and next_round["round"] == 2
    assert (await call("decision", resubmit))["status"] == "error"


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("verdict", ["approve", "reject", "revise"])
async def test_interrupted_handler(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, when: str, verdict: str
) -> None:
    wait = await start_wait()
    answer = await call("decision", wait)
    _ = await attest(monkeypatch, tmp_path, answer, verdict)
    command = continuation(wait, answer)
    with monkeypatch.context() as patch:
        patch.setattr(workflow_decision, "decision_transaction", interrupt(when))
        assert (await call("decision", command))["status"] == "error"

    recovered = await call("decision", command)

    assert recovered["dispatched"] == (when == "before"), recovered
    assert not (await call("decision", command))["dispatched"]
    if verdict == "reject":
        assert recovered["state"] == "rejected" and recovered["next_phase"] is None
        assert not (await call("resume", {"run_id": wait["run_id"]}))["resumable"]
        assert (await call("write", {"status": "failed"}, "review"))["status"] != "ok"


def interrupt(
    when: str,
) -> Callable[[Path], AbstractContextManager[sqlite3.Connection]]:
    @contextmanager
    def fail(root: Path) -> Iterator[sqlite3.Connection]:
        with decision_transaction(root) as db:
            yield db
            if when == "before":
                raise OSError("interrupted before commit")
        raise OSError("lost reply after commit")

    return fail


async def test_staged_candidate_and_old_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    head = "a" * 40
    tree = "b" * 40

    def git(root: Path, *args: str) -> bytes:
        return (head if args[0] == "rev-parse" else tree).encode()

    monkeypatch.setattr("cortex.experience.decision_evidence.runtime_git", git)
    wait = await start_wait()
    wait["inputs"] = {"candidate": "staged", "expires_at": EXPIRY}
    answer = await call("decision", wait)
    _ = await attest(monkeypatch, tmp_path, answer)
    command = continuation(wait, answer)
    assert (await call("decision", {**command, "inputs": wait["inputs"]}))[
        "status"
    ] == "error"
    tree = "c" * 40

    result = await call("decision", command)

    assert result["error"] == "evidence_changed"
    assert (await call("decision", command))["status"] == "error"


async def test_rejected_and_unavailable_branches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    wait = await start_wait()
    mixed = await call("preview", {"wait": wait, "skips": {}})
    assert mixed == {"status": "unavailable", "reason": "Preview a wait separately"}
    assert (await call("decision", wait, pipeline="fix"))["status"] == "error"
    assert (
        await call(
            "decision",
            {**wait, "parent_run_id": wait["run_id"], "parent_phase": "verify"},
        )
    )["status"] == "error"
    answer = await call("decision", wait)
    _ = await attest(monkeypatch, tmp_path, answer, "reject")
    replace = continuation(wait, answer, "replace")
    assert (await call("decision", replace))["status"] == "error"
    assert (await call("decision", continuation(wait, answer)))["state"] == "rejected"
    assert (await call("decision", replace))["status"] == "error"
    assert (await call("clear"))["status"] == "error"
    assert (await call("timeline", {"run_id": wait["run_id"]}))["blocker"] == "rejected"


async def test_authorization_deadline_does_not_pause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = await start_wait()
    answer = await call("decision", request)
    _ = await attest(monkeypatch, tmp_path, answer)
    monkeypatch.setattr(
        authority, "decision_time", lambda: datetime(2100, 1, 1, tzinfo=UTC)
    )

    expired = await call("decision", continuation(request, answer))

    assert expired["error"] == "expired"
    assert (await call("status"))["gate"] == read_projection(tmp_path, request)


def read_projection(root: Path, request: dict[str, object]) -> dict[str, object]:
    run = read_run(root, str(request["run_id"]))
    assert run.gate and run.gate.receipt is None
    return run.gate.projection()


@pytest.mark.parametrize("damage", ["owner", "request_digest", "receipt", "subject"])
async def test_damaged_wait_refuses_dispatch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, damage: str
) -> None:
    request = await start_wait()
    answer = await call("decision", request)
    _ = await attest(monkeypatch, tmp_path, answer)
    run = read_run(tmp_path, str(request["run_id"]))
    gate = run.gate
    assert gate
    if damage == "owner":
        run.owner = ".."
    elif damage == "subject":
        gate.subject = gate.subject.model_copy(update={"action": "wrong"})
    else:
        setattr(gate, damage, "a" * (32 if damage == "receipt" else 64))
    with decision_transaction(tmp_path) as db:
        write_run(db, run)

    assert (await call("decision", continuation(request, answer)))["status"] == "error"


async def test_occupied_workflow_refuses_adoption(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    request = await start_wait()
    answer = await call("decision", request)
    _ = await attest(monkeypatch, tmp_path, answer)

    with monkeypatch.context() as patch:
        patch.setattr(
            "cortex.tools.session.pipeline_handoff_session._claim_run_id",
            Mock(return_value=None),
        )
        denied = await call("decision", continuation(request, answer))

    assert denied["status"] == "error"
    assert read_projection(tmp_path, request)["state"] == WAITING


@pytest.mark.parametrize(
    ("raw", "state"),
    [
        ("{", "failed"),
        ("[]", "failed"),
        ('{"status":"waiting_for_decision"}', "failed"),
        ('{"phase_status":"pending"}', "pending"),
    ],
)
async def test_phase_projection_cannot_manufacture_a_gate(raw: str, state: str) -> None:
    started = await call("init")
    directory = Path(str(started["pipeline_dir"]))
    _ = (directory / "code-result.json").write_text(raw)

    status = await call("status")

    assert status["phases"] == {"code": state} and "gate" not in status
    _ = (directory / "pipeline.json").write_text("[]")
    assert (await call("status"))["status"] == "error"


async def test_task_while_waiting() -> None:
    wait = await start_wait()
    assert (await call("decision", wait))["state"] == WAITING
    assert (await call("write_task", {"any": "task"}, "review"))["status"] == "error"
    assert (await call("status"))["phases"] == {"select": "completed"}


async def test_cannot_wait_during_work() -> None:
    request = await start_wait()
    assert (await call("mark_running", {}, "code"))["status"] == "ok"
    assert (await call("decision", request))["status"] == "error"
