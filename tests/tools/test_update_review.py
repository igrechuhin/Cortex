"""Manage review-only transitions with inert scripted Git and disposable packages."""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from zipfile import ZipFile

import pytest

from cortex.experience import decision_authority
from cortex.experience.decision_store import decision_transaction, stored_decision
from cortex.experience.decisions import DecisionCommand, DecisionOperation, op_decision
from cortex.experience.update_review import (
    UPDATE_PIPELINE,
    UpdateReason,
    affected_assets,
)
from cortex.setup.updates.checkout import advance_source
from cortex.setup.updates.scheduler import installation_lock, run_update
from cortex.setup.updates.source import ReviewRequired
from cortex.setup.updates.state import Installation, set_paused
from cortex.tools.session import decision_queue as queue
from cortex.tools.session import workflow_preview
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from cortex.tools.session.queue_sources import project_queue
from cortex.tools.session.update_status import UpdateStatus
from tests.tools.pipeline_handoff_test_support import (
    patch_pipeline_handoff_project_root,
)
from tests.tools.test_plugin_updates import Setup
from tests.tools.test_plugin_updates_candidates import (
    stage_test_candidate,
    verified_hosts,
)


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Setup:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "runtime"))
    return Setup(tmp_path.resolve(), monkeypatch)


def test_pin_before_advance(setup: Setup) -> None:
    state = setup.bind()
    state.checked_out = setup.git.head
    setup.git.new_pin = "b" * 40

    with pytest.raises(ReviewRequired) as error:
        advance_source(state, setup.git.remote, setup.git)

    proposal = error.value.proposal
    assert proposal.difference.reason == UpdateReason.PIN
    assert proposal.difference.previous == setup.git.pin
    assert proposal.difference.proposed == setup.git.new_pin
    assert setup.git.head == proposal.difference.checkout != setup.git.remote
    assert proposal.candidate is None and state.pending is None


def change_startup(setup: Setup) -> None:
    changed = setup.source / "src/cortex/setup/plugin_start.py"
    changed.parent.mkdir()
    _ = changed.write_bytes(b"changed")
    with ZipFile(setup.wheel, "a") as wheel:
        wheel.writestr("cortex/setup/plugin_start.py", changed.read_bytes())


def test_hook_after_assembly(setup: Setup) -> None:
    state = setup.bind()
    change_startup(setup)
    state.checked_out = setup.git.head

    with (
        patch(
            "cortex.setup.updates.candidate.verify_distribution",
            verified_hosts,
        ),
        pytest.raises(ReviewRequired) as error,
    ):
        stage_test_candidate(state, setup.git.remote, setup.git)

    proposal = error.value.proposal
    assert proposal.difference.reason == UpdateReason.HOST
    assert proposal.difference.affected == ("claude/startup", "codex/startup")
    assert proposal.difference.previous == state.policy != proposal.difference.proposed
    assert proposal.candidate and proposal.candidate.wheel.exists()
    assert setup.git.head == state.checked_out == setup.git.remote
    assert state.pending is None


def test_public_difference_does_not_include_paths() -> None:
    assets = {
        "codex/plugins/cortex/.mcp.json": "private",
        "claude/plugins/cortex/dist/example.py": "private",
        "codex/plugins/cortex/manifest": "private",
    }

    assert affected_assets({}, assets) == (
        "claude/startup",
        "codex/launcher",
        "codex/manifest",
    )
    with pytest.raises(ValueError):
        _ = affected_assets({"private/secret": "value"}, {})


@pytest.mark.parametrize("reason", list(UpdateReason))
def test_update_details(setup: Setup, reason: UpdateReason) -> None:
    original = setup.bind()
    if reason == UpdateReason.PIN:
        setup.git.new_pin = "5" * 40
    else:
        change_startup(setup)
    with patch("cortex.setup.updates.candidate.verify_distribution", verified_hosts):
        run_update(setup.home, stage_test_candidate, setup.git, lambda: 10)
    state = Installation.read(setup.home)
    status = UpdateStatus.capture(setup.home)
    (item,) = project_queue(setup.source).items

    assert state.failures == 0 and state.retry_at == 910
    assert status.pending is None and state.active == original.active
    assert status.checked_out == setup.git.head
    assert status.update and status.update.reason == reason
    assert (
        status.request_id == item.request_id and status.request_digest == item.evidence
    )
    assert (
        status.update == item.update and status.required_action == item.required_action
    )
    assert item.update and item.update.target == setup.git.remote
    assert str(setup.home) not in item.model_dump_json() + status.model_dump_json()


def test_two_installations_share_source_not_authority(setup: Setup) -> None:
    _ = setup.bind()
    setup.git.new_pin = "b" * 40
    with installation_lock(setup.home):
        run_update(setup.home, advance_source, setup.git, lambda: 10)
        assert not project_queue(setup.source).items
    run_update(setup.home, advance_source, setup.git, lambda: 10)
    first = UpdateStatus.capture(setup.home)
    run_update(setup.home, advance_source, setup.git, lambda: 1000)
    assert UpdateStatus.capture(setup.home).request_id == first.request_id
    setup.home = setup.home.parent / "second"
    _ = setup.bind()
    run_update(setup.home, advance_source, setup.git, lambda: 10)
    other = UpdateStatus.capture(setup.home)

    assert first.update == other.update and first.request_id != other.request_id
    assert first.request_digest != other.request_digest
    assert len(project_queue(setup.source).items) == 2


def tick(setup: Setup, now: float) -> Installation:
    run_update(setup.home, stage_test_candidate, setup.git, lambda: now)
    return Installation.read(setup.home)


def propose_change(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, *, host: bool
) -> Installation:
    _ = setup.bind()
    if host:
        _ = (setup.synapse / "new").write_text("private test material")
    else:
        setup.git.new_pin = "c" * 40
    monkeypatch.setattr(
        "cortex.setup.updates.candidate.verify_distribution", verified_hosts
    )
    return tick(setup, 10)


def attest_update(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, verdict: str
) -> DecisionCommand:
    state = Installation.read(setup.home)
    review = state.review
    assert review
    with decision_transaction(setup.source) as db:
        saved = stored_decision(db, review.request_id)
        assert saved
    attestation = {
        "project_root": str(setup.source),
        "request_id": review.request_id,
        "request_digest": review.request_digest,
        "responder": "host",
        "kind": "operator",
        "verdict": verdict,
        "expires_at": "2099-01-01T00:00:00Z",
    }

    def read(_path: Path) -> bytes:
        return json.dumps([attestation]).encode()

    monkeypatch.setattr(decision_authority, "read_administrator_policy", read)
    return DecisionCommand(
        command=DecisionOperation.SUBMIT,
        subject=saved[0].subject,
        request_id=review.request_id,
    )


def answer_update(setup: Setup, monkeypatch: pytest.MonkeyPatch, verdict: str) -> None:
    command = attest_update(setup, monkeypatch, verdict)
    result = op_decision(setup.source, UPDATE_PIPELINE, command.model_dump_json())
    assert json.loads(result)["state"] == "answered"
    command.command = DecisionOperation.CONSUME
    assert "subject_mismatch" in op_decision(
        setup.source, UPDATE_PIPELINE, command.model_dump_json()
    )


@pytest.mark.parametrize("verdict", ["reject", "revise"])
def test_idle_review_and_terminal_verdict(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, verdict: str
) -> None:
    initial = propose_change(setup, monkeypatch, host=True)
    assert initial.review and initial.review.proposal.candidate

    with patch("cortex.setup.updates.candidate.assemble") as assemble:
        assert tick(setup, 910).outcome == "waiting for operator decision"
        assert tick(setup, 950).retry_at == 1810
        answer_update(setup, monkeypatch, verdict)
        set_paused(setup.home, True)
        assert tick(setup, 1810).retry_at == 1810
        set_paused(setup.home, False)
        first = tick(setup, 1810)
        last = tick(setup, 2710)

    expected = "rejected" if verdict == "reject" else "deferred for revision"
    assert first.outcome == last.outcome == expected
    assert last.review == initial.review and last.failures == 0
    assert last.active == initial.active and last.pending is None
    assert sum(args[0] == "fetch" for args in setup.git.calls) == 1
    assert len(project_queue(setup.source).items) == 1
    assemble.assert_not_called()


@pytest.mark.parametrize(
    "drift", ["target", "pin", "bootstrap", "revoke", "policy", "wheel"]
)
def test_supersede_stale_approval(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, drift: str
) -> None:
    state = propose_change(setup, monkeypatch, host=drift in {"policy", "wheel"})
    assert state.review
    answer_update(setup, monkeypatch, "approve")
    if drift == "target":
        setup.git.remote = "1" * 40
    elif drift == "pin":
        setup.git.new_pin = "2" * 40
    elif drift == "bootstrap":
        _ = state.bootstrap.write_bytes(b"changed")
    elif drift == "revoke":
        monkeypatch.setattr(
            decision_authority, "read_administrator_policy", Mock(return_value=b"[]")
        )
    else:
        candidate = state.review.proposal.candidate
        assert candidate
        if drift == "policy":
            _ = (candidate.wheel.parent / "package/claude/example").write_text("drift")
        else:
            candidate.wheel.unlink()

    new = tick(setup, 910)

    assert new.review and new.review.request_id != state.review.request_id
    assert new.pending is None and new.active == state.active
    (item,) = project_queue(setup.source).items
    assert item.request_id == new.review.request_id and item.state == "pending"


def test_request_storage_recovery(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    initial = propose_change(setup, monkeypatch, host=False)
    assert initial.review
    # AI: Recovery after losing the installation write must find the same request.
    initial.review = None
    initial.save(setup.home)
    (original,) = project_queue(setup.source).items

    restored = tick(setup, 910)

    assert restored.review and restored.review.request_id == original.request_id
    assert len(project_queue(setup.source).items) == 1


def test_expired_pending_review(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    from datetime import UTC, datetime

    initial = propose_change(setup, monkeypatch, host=False)
    now = datetime(2040, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(
        "cortex.setup.updates.review.decision_time", Mock(return_value=now)
    )
    changed = tick(setup, 910)

    assert initial.review and changed.review
    assert initial.review.request_id != changed.review.request_id
    assert changed.pending is None and changed.failures == 0


def test_storage_error_keeps_working_package(setup: Setup) -> None:
    original = setup.bind()
    setup.git.new_pin = "b" * 40
    with patch("cortex.setup.updates.scheduler.request_update", side_effect=OSError):
        blocked = tick(setup, 10)

    assert blocked.active == original.active and blocked.pending is None
    assert blocked.failures == 1 and blocked.outcome == "review unavailable"


def grant_local_import(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    grant = {
        "server_root": str(root),
        "project_root": str(root),
        "reader": None,
        "can_import": True,
    }
    monkeypatch.setattr(queue, "get_access_token", Mock(return_value=None))
    monkeypatch.setattr(
        queue, "get_context", Mock(return_value=Mock(transport="stdio"))
    )
    monkeypatch.setattr(
        queue,
        "read_administrator_policy",
        Mock(return_value=json.dumps([grant]).encode()),
    )
    monkeypatch.setattr(
        workflow_preview, "resolve_project_root_passively", AsyncMock(return_value=root)
    )
    patch_pipeline_handoff_project_root(monkeypatch, root)


async def respond_to_update(request_id: str) -> None:
    result = await pipeline_handoff(operation="queue")
    (item,) = json.loads(result)["items"]
    data = {key: item[key] for key in ("request_id", "project", "revision", "item_id")}
    data["command"] = "respond"
    reply = await pipeline_handoff(
        operation="decision", pipeline=item["pipeline"], data=data
    )

    assert json.loads(reply)["state"] == "answered"
    assert item["request_id"] == request_id
    refused = await pipeline_handoff(operation="init", pipeline=UPDATE_PIPELINE)
    assert "Unknown pipeline" in refused


def test_managed_queue_response_through_handoff(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = propose_change(setup, monkeypatch, host=True)
    assert state.review
    _ = attest_update(setup, monkeypatch, "approve")
    grant_local_import(setup.source, monkeypatch)

    asyncio.run(respond_to_update(state.review.request_id))

    assert project_queue(setup.source).items[0].next_action == "check_managed_update"
