"""Real handoff routing with disposable decisions and a separate host reader."""

import asyncio
import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest
from fastmcp.server.auth.auth import AccessToken
from pydantic import BaseModel, Field, ValidationError

from cortex.core import operator_plan_holds
from cortex.core.plan_archive_category import ReversibleArchiveCategory
from cortex.experience import decision_authority as authority
from cortex.experience import decision_evidence as evidence
from cortex.experience import decision_store as store
from cortex.experience import decisions
from cortex.setup.updates.state import Installation
from cortex.tools.execution.pre_commit_ordered_receipt import OrderedCommitReceipt
from cortex.tools.plans import reversible_archive_policy
from cortex.tools.plans.completion_transaction_models import (
    ReversibleArchiveAction,
    ReversibleArchiveRequest,
)
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from cortex.tools.session.workflow_rerun import RerunRequest
from tests.tools.pipeline_handoff_test_support import (
    patch_pipeline_handoff_project_root,
)

_SUBJECT = {
    "run_id": "run",
    "step_id": "step",
    "attempt_id": "attempt",
    "action": "review",
    "scope": "plan:example",
}
_INPUTS: dict[str, object] = {
    "plan": "plan",
    "materials": ["file", "absent"],
    "expires_at": "2099-01-01T00:00:00Z",
    "candidate": "staged",
}
_PRIVATE = "review text sentinel"


class _Host(BaseModel):
    root: Path
    head: str = "a" * 40
    tree: str = "b" * 40
    policy: list[dict[str, object]] = Field(default_factory=list[dict[str, object]])
    request_id: str = ""

    def candidate(self, root: Path, *args: str) -> bytes:
        assert root == self.root
        return (self.head if args[0] == "rev-parse" else self.tree).encode()

    def read_policy(self, path: Path) -> bytes:
        assert path.name == "cortex-operator-decisions.json"
        return json.dumps(self.policy).encode()

    async def send(self, command: str, /, **changes: object) -> dict[str, object]:
        fields = (
            {"inputs": _INPUTS}
            if command == "create"
            else {"request_id": self.request_id}
        )
        raw = await pipeline_handoff(
            operation="decision",
            pipeline="implement",
            data={"command": command, "subject": _SUBJECT, **fields, **changes},
        )
        return cast(dict[str, object], json.loads(raw))

    async def propose(self, verdict: str = "approve", kind: str = "operator") -> None:
        result = await self.send("create")
        assert result["status"] == "ok"
        self.request_id = str(result["request_id"])
        self.policy = [
            {
                "project_root": str(self.root),
                "request_id": self.request_id,
                "request_digest": result["request_digest"],
                "responder": "reviewer",
                "kind": kind,
                "verdict": verdict,
                "expires_at": "2099-01-01T00:00:00Z",
                "feedback": _PRIVATE,
                "feedback_reader": ["client", "issuer", "editor"],
            }
        ]


@pytest.fixture
def host(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Host:
    root = tmp_path.resolve() / "project"
    root.mkdir()
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    patch_pipeline_handoff_project_root(monkeypatch, root)
    for name in ("plan", "file"):
        _ = (root / name).write_text("original")
    instance = _Host(root=root)
    monkeypatch.setattr(evidence, "runtime_git", instance.candidate)
    monkeypatch.setattr(authority, "read_administrator_policy", instance.read_policy)
    return instance


@pytest.mark.parametrize(
    ("kind", "verdict"), [("operator", "approve"), ("system", "reject")]
)
async def test_import_then_consume_exactly_once(
    host: _Host, kind: str, verdict: str
) -> None:
    await host.propose(verdict, kind)
    submitted = await host.send("submit")
    consumed = await host.send("consume")
    status = await host.send("status")
    assert submitted["state"] == "answered" and "receipt" not in submitted
    assert consumed["verdict"] == verdict and consumed["receipt"]
    assert status["state"] == "consumed" and "receipt" not in status
    assert _PRIVATE not in str([submitted, consumed, status])
    assert (await host.send("consume"))["error"] == "inactive_request"


@pytest.mark.parametrize("field", list(_SUBJECT))
async def test_reject_changed_subject(host: _Host, field: str) -> None:
    await host.propose()
    _ = await host.send("submit")
    result = await host.send("consume", subject={**_SUBJECT, field: "other"})
    assert result["error"] == "subject_mismatch"
    assert (await host.send("consume"))["receipt"]


async def test_cross_project_pipeline_and_generation(
    host: _Host, tmp_path: Path
) -> None:
    await host.propose()
    _ = await host.send("submit")
    data = json.dumps(
        {"request_id": host.request_id, "subject": _SUBJECT, "command": "consume"}
    )
    other = decisions.op_decision(tmp_path, "implement", data)
    wrong = decisions.op_decision(host.root, "commit", data)
    assert "unknown_request" in other and "subject_mismatch" in wrong
    assert (await host.send("consume", request_id="b" * 32))[
        "error"
    ] == "unknown_request"
    assert (await host.send("create"))["status"] == "error"


async def test_refuse_agent_payloads(host: _Host) -> None:
    await host.propose()
    copied = host.policy.pop()
    _ = (host.root / "cortex-operator-decisions.json").write_text(json.dumps([copied]))
    assert (await host.send("submit"))["error"] == "unverified_answer"
    for payload in (
        copied,
        {"approved": True},
        {"operation": "write"},
        {"verifier": "fake"},
    ):
        assert (await host.send("submit", **payload))["status"] == "error"
    assert (await host.send("create", request_id=host.request_id))["status"] == "error"
    assert (await host.send("submit", inputs=_INPUTS))["status"] == "error"
    assert (await host.send("status"))["state"] == "pending"


@pytest.mark.parametrize("change", ["revoke", "substitute", "expire", "during"])
async def test_authority_or_expiry_changes(
    host: _Host, change: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await host.propose()
    _ = await host.send("submit")
    if change == "revoke":
        host.policy.clear()
    elif change == "substitute":
        host.policy[0]["responder"] = "substitute"
    else:
        now = datetime(2099, 1, 1, tzinfo=UTC)
        before = datetime(2027, 1, 1, tzinfo=UTC)
        clock = iter([before, before, now] if change == "during" else [now])
        monkeypatch.setattr(authority, "decision_time", lambda: next(clock, now))

    result = await host.send("consume")

    reason = "expired" if change in ("expire", "during") else "authority_changed"
    assert result["error"] == reason
    assert (await host.send("status"))["reason"] == reason
    assert (await host.send("consume"))["error"] == "inactive_request"


@pytest.mark.parametrize(
    "change", ["plan", "file", "absent", "link", "head", "tree", "removed"]
)
async def test_invalidate_evidence_drift(host: _Host, change: str) -> None:
    await host.propose()
    _ = await host.send("submit")
    if change in ("head", "tree"):
        setattr(host, change, "f" * 40)
    elif change in ("link", "removed"):
        (host.root / "file").unlink()
        if change == "link":
            (host.root / "file").symlink_to("plan")
    else:
        _ = (host.root / change).write_text("changed" if change != "absent" else "")

    refused = await host.send("consume")

    assert refused["error"] == "evidence_changed"
    assert (await host.send("status"))["state"] == "invalidated"


async def test_competing_answers_and_consumers(
    host: _Host, monkeypatch: pytest.MonkeyPatch
) -> None:
    await host.propose()
    approvals = host.policy[0]
    alternatives = iter(["approve", "reject"])

    def race(_path: Path) -> bytes:
        return json.dumps([{**approvals, "verdict": next(alternatives)}]).encode()

    monkeypatch.setattr(authority, "read_administrator_policy", race)
    answers = await asyncio.gather(host.send("submit"), host.send("submit"))
    monkeypatch.setattr(authority, "read_administrator_policy", host.read_policy)
    results = await asyncio.gather(host.send("consume"), host.send("consume"))

    assert sum(answer["status"] == "ok" for answer in answers) == 1
    assert sum("receipt" in result for result in results) == 1
    with store.decision_transaction(host.root) as db:
        saved = store.stored_decision(db, host.request_id)
        assert saved and saved[1].answer and saved[1].answer.responder == "reviewer"


@pytest.mark.parametrize("operation", ["submit", "consume"])
async def test_interruption_before_commit_rolls_back(
    host: _Host, operation: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    await host.propose()
    if operation == "consume":
        _ = await host.send("submit")

    def fail(db: sqlite3.Connection, key: str, event: store.ReviewEvent) -> None:
        store.record_review_event(db, key, event)
        raise OSError("before commit")

    with monkeypatch.context() as patch:
        patch.setattr(decisions, "record_review_event", fail)
        assert (await host.send(operation))["status"] == "error"

    assert (await host.send(operation))["status"] == "ok"
    assert (await host.send(operation))["error"] == "inactive_request"


async def test_refresh_and_revision(host: _Host) -> None:
    await host.propose("revise")
    original = host.request_id
    _ = await host.send("submit")
    assert (await host.send("refresh"))["error"] == "inactive_request"
    _ = (host.root / "file").write_text("changed")
    refreshed = await host.send("refresh")
    host.request_id = str(refreshed["request_id"])
    assert refreshed["round"] == 1 and refreshed["generation"] == 2
    assert (await host.send("submit"))["error"] == "unverified_answer"
    host.policy[0].update(
        request_id=host.request_id, request_digest=refreshed["request_digest"]
    )
    _ = await host.send("submit")
    assert (await host.send("revise"))["error"] == "inactive_request"
    _ = await host.send("consume")
    _ = (host.root / "file").write_text("revised")
    revised = await host.send("revise")
    assert revised["round"] == 2 and revised["generation"] == 3
    assert revised["request_id"] not in (original, host.request_id)
    for key in (original, host.request_id):
        assert (await host.send("status", request_id=key))["state"] == "superseded"
        assert (await host.send("consume", request_id=key))[
            "error"
        ] == "inactive_request"


async def test_refresh_rollback(host: _Host, monkeypatch: pytest.MonkeyPatch) -> None:
    await host.propose()
    assert (await host.send("refresh", inputs={**_INPUTS, "materials": []}))[
        "error"
    ] == "subject_mismatch"

    def fail(_db: sqlite3.Connection, _request: evidence.DecisionRequest) -> None:
        raise OSError("lost before successor")

    with monkeypatch.context() as patch:
        patch.setattr(decisions, "save_decision", fail)
        assert (await host.send("refresh"))["status"] == "error"

    assert (await host.send("status"))["state"] == "pending"
    assert (await host.send("refresh"))["round"] == 1


@pytest.mark.parametrize("operation", ["submit", "consume"])
async def test_lost_response_after_commit(
    host: _Host, monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    await host.propose()
    if operation == "consume":
        _ = await host.send("submit")

    @contextmanager
    def fail_after_commit(root: Path) -> Iterator[sqlite3.Connection]:
        with store.decision_transaction(root) as connection:
            yield connection
        raise OSError("lost after commit")

    with monkeypatch.context() as patch:
        patch.setattr(decisions, "decision_transaction", fail_after_commit)
        assert (await host.send(operation))["status"] == "error"

    assert (await host.send(operation))["error"] == "inactive_request"
    state = "consumed" if operation == "consume" else "answered"
    assert (await host.send("status"))["state"] == state


async def test_feedback_access(
    host: _Host, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    await host.propose("revise")
    assert (await host.send("feedback"))["error"] == "restricted_feedback"
    _ = await host.send("submit")
    assert (await host.send("feedback"))["error"] == "restricted_feedback"
    token = AccessToken(
        token="fixture",
        client_id="client",
        scopes=["cortex:decisions:feedback"],
        subject="editor",
        claims={"iss": "other"},
    )
    monkeypatch.setattr(authority, "get_access_token", lambda: token)
    assert (await host.send("feedback"))["error"] == "restricted_feedback"
    token.claims["iss"] = "issuer"
    assert (await host.send("feedback"))["feedback"] == _PRIVATE
    token.expires_at = 1
    assert (await host.send("feedback"))["error"] == "restricted_feedback"
    assert _PRIVATE not in caplog.text
    with store.decision_transaction(host.root) as db:
        assert _PRIVATE.encode() not in db.serialize()


async def test_history_generation_guard(host: _Host) -> None:
    await host.propose()
    _ = await host.send("submit")
    with store.decision_transaction(host.root) as db:
        _ = db.execute("UPDATE decision_requests SET generation=12")
    assert (await host.send("consume"))["status"] == "error"
    assert (await host.send("status", request_id=None))["status"] == "error"


async def test_policy_isolation(host: _Host, monkeypatch: pytest.MonkeyPatch) -> None:
    await host.propose()
    _ = await host.send("submit")
    receipt = await host.send("consume")
    raw = json.dumps(receipt).encode()

    def wrong_policy(_path: Path) -> bytes:
        return raw

    monkeypatch.setattr(operator_plan_holds, "read_administrator_policy", wrong_policy)
    monkeypatch.setattr(
        reversible_archive_policy, "read_administrator_policy", wrong_policy
    )
    archive = ReversibleArchiveRequest(
        plan_file_name="example.md",
        action=ReversibleArchiveAction.ARCHIVE,
        category=ReversibleArchiveCategory.REFERENCE,
        approval_id=str(receipt["receipt"]),
        expected_sha256="a" * 64,
        expected_roadmap_sha256="b" * 64,
        expected_history_sha256=None,
        reason="example",
    )
    assert str(host.root / "plan") not in operator_plan_holds.read_operator_plan_holds()
    with pytest.raises(PermissionError):
        reversible_archive_policy.verify_archive_approval(host.root, archive)
    for model in (RerunRequest, OrderedCommitReceipt, Installation):
        with pytest.raises(ValidationError):
            _ = model.model_validate_json(raw)
    for unsupported in ("commit", "push", "deploy", "trust"):
        assert (await host.send(unsupported, receipt=receipt))["status"] == "error"
