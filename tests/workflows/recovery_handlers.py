"""Observe decisions in Cortex with a private manifest, worker and inert Git writer."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import cast
from unittest.mock import MagicMock, patch

import pytest

from cortex.core.context_logging import MCPContext
from cortex.core.models import ModelDict
from cortex.tools.execution import pre_commit_final_adapter as adapter
from cortex.tools.execution import pre_commit_ordered_receipt as durable
from cortex.tools.execution.pre_commit_final_tree import (
    FinalSwiftResult,
    StagedCandidate,
)
from cortex.tools.execution.pre_commit_final_worker_proof import (
    attach_worker_proof,
    final_worker_challenge,
    worker_challenge_env,
)
from cortex.tools.execution.pre_commit_ordered import OrderedGate, ordered_gate
from cortex.tools.execution.pre_commit_ownership import current_owner, request_owner
from cortex.tools.execution.session_paths import session_dir
from tests.workflows.recovery_trial import Event, Fault, State, WorkerState

_RUN = "123456789abc"
_MESSAGE = "Example"
_PHASES = ("preflight", "docs", "candidate")
_CHECKS = "fix_errors quality format synapse_format synapse_lint spelling type_check tests static_parity build_parity docs markdown candidate"


def _client(name: str) -> MCPContext:
    return cast(MCPContext, MagicMock(session_id=name))


def _staged_tree(root: Path) -> StagedCandidate:
    return StagedCandidate(
        root=str(root),
        head="parent",
        index_hash="a" * 64,
        tree="tree-a",
        branch="refs/heads/main",
    )


def _phase_manifest(root: Path, phases: tuple[str, ...]) -> frozenset[str]:
    path = session_dir(root) / _RUN / "commit" / "pipeline.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = {
        name: {"phase_status": "completed", "status": "complete"} for name in phases
    }
    _ = path.write_text(
        json.dumps({"session_id": _RUN, "pipeline": "commit", "phases": rows})
    )
    # BELIEF: this private manifest has just been persisted with the three phase keys.
    return frozenset(json.loads(path.read_bytes())["phases"])


def _envelope(owner: str) -> dict[str, object]:
    tests = {"success": True, "tests_passed": 1, "tests_failed": 0, "coverage": 0.99}
    return {
        "status": "completed",
        "owner": owner,
        "markdown_result": {"status": "success", "files_with_errors": 0},
        "result": {
            "language": "swift",
            "status": "success",
            "success": True,
            "full_suite_validated": True,
            "checks_performed": _CHECKS.split(),
            "results": {"tests": tests},
        },
    }


class FinalRequest:
    def __init__(self, root: Path, owner: str) -> None:
        self.root = root
        self.job = root / "terminal.json"
        self.owner = owner
        self.capture = MagicMock(return_value=_staged_tree(root))
        self.writer = MagicMock(return_value="local")
        self.event = Event.FINISH
        self.previous = ""

    @contextmanager
    def isolated(self) -> Iterator[None]:
        with pytest.MonkeyPatch.context() as scope:
            scope.setattr(adapter, "get_session_id", MagicMock(return_value=_RUN))
            scope.setattr(
                adapter, "quality_gate_job_path", MagicMock(return_value=self.job)
            )
            scope.setattr(adapter, "capture_staged_candidate", self.capture)
            scope.setattr(adapter, "commit_verified_tree", self.writer)
            scope.setattr(adapter, "_ATTEMPTS", {})
            scope.setattr(adapter, "_RECEIPTS", {})
            _ = _phase_manifest(self.root, _PHASES)
            token = ordered_gate.set(OrderedGate.COMMIT)
            try:
                yield
            finally:
                ordered_gate.reset(token)

    async def worker(self) -> ModelDict:
        (challenge,) = worker_challenge_env().values()
        name = self.owner
        if self.event == Event.FOREIGN:
            name = "B" if name == "A" else "A"
        with request_owner(_client(name)):
            payload = _envelope(current_owner())
        with final_worker_challenge(challenge, worker=True):
            attach_worker_proof(self.job, payload)
        signed = json.dumps(payload)
        if self.event == Event.TIMEOUT:
            self.previous = signed
            self.job.unlink(missing_ok=True)
            return {"status": "error", "preflight_passed": False}
        if self.event == Event.OLD:
            assert self.previous and self.previous != signed
            signed = self.previous
        _ = self.job.write_text(signed)
        return {"status": "success", "preflight_passed": True}

    async def submit(self, prefix: str = "") -> ModelDict:
        return await adapter.staged_swift_gate(
            self.root,
            intent=prefix + "ordered-final",
            ctx=_client(self.owner),
            timeout=30,
            threshold=0.9,
            test_filter=None,
            invoke=self.worker,
            expected_tree="tree-a",
            commit_message=_MESSAGE,
        )

    async def finish(self, state: State, event: Event, fault: Fault) -> State:
        with self.isolated(), pytest.MonkeyPatch.context() as scope:
            if event == Event.OLD:
                # AI: isolate the challenge. The old payload has the right owner and path.
                self.event = Event.TIMEOUT
                assert (await self.submit()).get("status") == "error"
                if fault == Fault.OLD:
                    scope.setattr(
                        adapter, "verify_worker_proof", MagicMock(return_value=True)
                    )
            if fault == Fault.FOREIGN and event == Event.FOREIGN:
                scope.setattr(adapter, "envelope_owned", MagicMock(return_value=True))
            self.event = event
            result = await self.submit()
            if result.get("staged_final_authorized"):
                return state.model_copy(
                    update={
                        "worker": WorkerState.FINISHED,
                        "receipt": 1 if event == Event.OLD else state.attempt,
                    }
                )
            assert "authenticated terminal result" in str(result.get("error")), result
            return state

    async def request_commit(self, state: State, fault: Fault) -> State:
        # AI: withdraw each prerequisite *after* verification so missing evidence
        # alone separates the negative cases from a real commit request.
        with self.isolated(), pytest.MonkeyPatch.context() as scope:
            assert (await self.submit()).get("staged_final_authorized")
            if state.commits:
                _ = await self.submit("commit-")
            phases = _phase_manifest(self.root, tuple(sorted(state.phases)))
            if fault == Fault.MISSING_PHASE and len(phases) == 2:
                scope.setattr(
                    adapter,
                    "staged_final_preparation_complete",
                    MagicMock(return_value=True),
                )
            if state.changed:
                self.capture.return_value = _staged_tree(self.root).model_copy(
                    update={"tree": "tree-b"}
                )
            _ = await self.submit("commit-")
            return state.model_copy(
                update={"commits": self.writer.call_count, "phases": phases}
            )


def _publication(root: Path, state: State) -> durable.OrderedCommitReceipt:
    return durable.OrderedCommitReceipt(
        version=2,
        run_id=_RUN,
        candidate=_staged_tree(root),
        message_hash=durable.hash_message(_MESSAGE),
        verified_at=100,
        inputs=durable.CommitInputs(sources="a" * 64, products="b" * 64),
        transaction="c" * 32,
        commit_sha="d" * 40 if state.commits else None,
        verdict=FinalSwiftResult(
            checks_passed=True,
            full_suite=True,
            reused_tests=False,
            tests_executed=1,
            tests_failed=0,
            coverage=0.99,
            required_coverage=0.90,
        ),
    )


def recover_publication(root: Path, state: State) -> State:
    receipt = _publication(root, state)
    # AI: a published result still describes the original tree after index drift.
    assert receipt.matches(_RUN, _MESSAGE, "tree-a")
    current = receipt.candidate
    if state.changed:
        current = current.model_copy(update={"tree": "tree-b"})
    with patch.object(durable, "time") as clock:
        clock.time.return_value = 101
        assert receipt.permits_retry(current, receipt.inputs) == (
            not state.commits and not state.changed
        )
        clock.time.return_value = 1100
        assert not receipt.permits_retry(current, receipt.inputs)
    return state.model_copy(update={"reply_lost": False})


def phase_observation(root: Path, event: Event) -> frozenset[str]:
    omitted = event.value.removeprefix("no_")
    return _phase_manifest(root, tuple(name for name in _PHASES if name != omitted))
