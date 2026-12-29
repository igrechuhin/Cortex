"""Approval cannot replace checkout checks, trust, reinstall or a verified launch."""

import asyncio
import json
from pathlib import Path
from unittest.mock import Mock
from zipfile import ZipFile

import pytest

from cortex.experience import decision_authority
from cortex.setup import plugin_inventory
from cortex.setup.updates import activation, prerequisites
from cortex.setup.updates.binding import policy_digest
from cortex.setup.updates.source import Deferred
from cortex.setup.updates.state import Installation, Release
from cortex.tools.execution.pre_commit_workspace import workspace_lease
from tests.tools.test_plugin_updates import Setup
from tests.tools.test_plugin_updates_launch import connect_release
from tests.tools.test_update_review import answer_update, propose_change, tick


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Setup:
    item = Setup(tmp_path.resolve(), monkeypatch)
    monkeypatch.setattr(activation, "git", item.git)
    return item


def give_evidence(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, fault: str = ""
) -> None:
    review = Installation.read(setup.home).review
    assert review
    change = review.proposal.difference
    hosts = ["codex", "claude"]
    row = {
        "project_root": str(setup.source),
        "installation": str(setup.home),
        "request_digest": review.request_digest,
        "expires_at": "2099-01-01T00:00:00Z",
        "reviewed_pin": change.pin,
        "managed_policy": change.managed_policy,
        "trusted": hosts,
        "reinstalled": hosts,
    }
    if fault in ("trusted", "reinstalled"):
        row[fault] = ["codex"]
    if fault == "pin":
        row["reviewed_pin"] = "e" * 40
    if fault == "installation":
        row["installation"] = "other"
    evidence = json.dumps([] if fault == "absent" else [row]).encode()
    monkeypatch.setattr(
        prerequisites, "read_administrator_policy", Mock(return_value=evidence)
    )


@pytest.mark.parametrize(
    "fault", ["absent", "trusted", "reinstalled", "pin", "dirty", "installation"]
)
def test_missing_prerequisite(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    initial = propose_change(setup, monkeypatch, host=True)
    original = policy_digest(setup.home / "marketplaces")
    answer_update(setup, monkeypatch, "approve")
    give_evidence(setup, monkeypatch, fault)
    if fault == "dirty":
        setup.git.dirty = " M edited"

    blocked = tick(setup, 910)

    assert blocked.pending is None and blocked.active == initial.active
    assert blocked.review == initial.review
    assert blocked.failures == int(fault == "dirty")
    assert policy_digest(setup.home / "marketplaces") == original


def test_pin_requires_independent_alignment(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = propose_change(setup, monkeypatch, host=False)
    answer_update(setup, monkeypatch, "approve")
    give_evidence(setup, monkeypatch)
    assert tick(setup, 910).pending is None
    assert not any("merge" in args for args in setup.git.calls)
    setup.git.head = setup.git.remote
    setup.git.pin = setup.git.new_pin

    def aligned(root: Path, *args: str) -> bytes:
        return (
            setup.git.head
            if root == setup.source and args[-1] == "HEAD"
            else setup.git.pin
        ).encode()

    monkeypatch.setattr(plugin_inventory, "runtime_git", aligned)
    give_evidence(setup, monkeypatch, "pin")
    assert tick(setup, 1810).pending is None
    give_evidence(setup, monkeypatch)

    candidate = tick(setup, 2710)
    selected = asyncio.run(activation.open_release(setup.home, connect_release))

    assert candidate.pending and selected == candidate.pending
    assert selected.requires_review
    active = Installation.read(setup.home)
    assert active.active == selected and active.previous == original.active
    assert active.review is None and active.policy == original.policy


def staged(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> Installation:
    original = propose_change(setup, monkeypatch, host=True)
    answer_update(setup, monkeypatch, "approve")
    give_evidence(setup, monkeypatch)
    state = tick(setup, 910)
    assert state.pending and state.active == original.active
    assert state.review and state.review.proposal.candidate == state.pending
    return state


def test_policy_switch(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    state = staged(setup, monkeypatch)
    assert state.review
    change = state.review.proposal.difference

    trial = asyncio.run(activation.open_release(setup.home, connect_release))

    final = Installation.read(setup.home)
    assert final.pending is None and final.review is None
    assert final.active == trial == state.pending and final.previous == state.active
    assert final.policy == change.proposed != state.policy
    assert tick(setup, 1810).outcome == "current"


@pytest.mark.parametrize(
    "fault", ["revoke", "stale", "wrong", "broken", "drift", "wheel", "policy"]
)
def test_trial_rechecks_each_boundary(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    state = staged(setup, monkeypatch)
    assert state.pending
    if fault == "revoke":
        monkeypatch.setattr(
            decision_authority, "read_administrator_policy", Mock(return_value=b"[]")
        )
    if fault == "stale":
        setup.git.remote = "3" * 40

    async def attempt(release: Release) -> Release:
        if release == state.pending:
            assert fault not in {"revoke", "stale"}
            if fault == "wrong":
                give_evidence(setup, monkeypatch, "installation")
            if fault == "broken":
                raise OSError("broken connection")
            damage_package(release, fault)
        return await connect_release(release)

    selected = asyncio.run(activation.open_release(setup.home, attempt))

    final = Installation.read(setup.home)
    assert selected == state.active == final.active
    assert final.pending is None and not final.trying
    assert final.policy == state.policy


def test_missing_checkpoint_cannot_launch_reviewed_package(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    state = staged(setup, monkeypatch)
    assert state.pending and state.pending.requires_review
    state.review = None
    state.save(setup.home)
    attempts: list[Release] = []

    async def connect(release: Release) -> Release:
        attempts.append(release)
        return await connect_release(release)

    selected = asyncio.run(activation.open_release(setup.home, connect))

    assert attempts == [state.active] and selected == state.active
    assert Installation.read(setup.home).pending is None
    with pytest.raises(ValueError, match="Missing managed review"):
        activation.confirm_launch(setup.home, state, state.pending)


def damage_package(release: Release, fault: str) -> None:
    if fault in {"drift", "policy"}:
        name = "managed" if fault == "drift" else "package"
        _ = (release.wheel.parent / name / "changed").write_text("drift")
    if fault == "wheel":
        (
            release.wheel.parent
            / "managed/claude/plugins/cortex/dist"
            / release.wheel.name
        ).unlink()


@pytest.mark.parametrize(
    "fault", ["identity", "wheel", "checksum", "policy", "review", "digest"]
)
def test_activation_refuses_unrelated_state(
    setup: Setup, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    state = staged(setup, monkeypatch)
    release = state.pending
    review = state.review
    assert release and review
    if fault == "identity":
        state.pending = release.model_copy(update={"wheel": setup.wheel})
    if fault == "wheel":
        wheel = (
            release.wheel.parent
            / "managed/codex/plugins/cortex/dist"
            / release.wheel.name
        )
        with ZipFile(wheel, "a") as archive:
            archive.writestr("changed", "checksum only")
    if fault == "checksum":
        state.pending = release.model_copy(update={"checksum": "0" * 64})
    if fault == "policy":
        state.policy = "3" * 64
    if fault == "review":
        state.review = None
    if fault == "digest":
        state.review = review.model_copy(update={"request_digest": "e" * 64})

    assert state.pending
    with pytest.raises(ValueError):
        prerequisites.verify_pending(setup.home, state, state.pending, setup.git)


def test_busy_at_promotion(setup: Setup, monkeypatch: pytest.MonkeyPatch) -> None:
    state = staged(setup, monkeypatch)
    assert state.pending

    with workspace_lease(setup.source, "e" * 12), pytest.raises(Deferred):
        prerequisites.verify_pending(setup.home, state, state.pending, setup.git)
