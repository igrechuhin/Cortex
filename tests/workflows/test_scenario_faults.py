"""Ensure fixture faults cannot be mistaken for expected workflow failures."""

import pytest

from tests.workflows.scenarios import Call, Workflow, run_workflow

_STOP = Call(phase="Preparation", prompt="Checkpoint first", reply={"ready": False})
_READY = Call(
    phase="Preparation",
    prompt="Checkpoint first",
    reply={"ready": True, "snapshot_ref": "checkpoint", "tree": "example"},
)
_PROOF = Call(
    phase="Checks",
    prompt="prepared stage tree example.",
    reply={"commit_sha": "local", "committed_tree": "example"},
)


@pytest.mark.parametrize(
    ("calls", "reason"),
    [
        ([Call(phase="Preparation", prompt="Checkpoint first")], "missing reply"),
        ([_READY], "exhausted replies"),
        ([_STOP, _PROOF], "unused replies"),
        ([_PROOF, _READY], "unexpected call"),
        (
            [_STOP.model_copy(update={"agent_type": "implement-code"})],
            "unexpected call",
        ),
        (
            [_STOP.model_copy(update={"prompt": "a different operation"})],
            "unexpected call",
        ),
    ],
)
def test_defective_fixtures_fail_independently(calls: list[Call], reason: str) -> None:
    with pytest.raises(AssertionError, match=reason):
        _ = run_workflow(Workflow.COMMIT, *calls)


def test_cleanup_cannot_hide_an_exhausted_reply_queue() -> None:
    # AI: The real Commit script catches missing cleanup calls and returns success.
    with pytest.raises(AssertionError, match="exhausted replies at call 2"):
        _ = run_workflow(
            Workflow.COMMIT, _READY, _PROOF, expected={"commit": "local@example"}
        )


def test_scripted_cleanup_interruption_remains_a_workflow_outcome() -> None:
    failure = Call(
        phase="Cleanup", prompt="Verify the local commit", interrupt="lost connection"
    )

    trace = run_workflow(
        Workflow.COMMIT, _READY, _PROOF, failure, expected={"commit": "local@example"}
    )

    assert trace.outcome["success"] is True
    assert trace.outcome["cleanup_error"] == "lost connection"


def test_stale_artifact_from_an_earlier_attempt_is_not_a_valid_result() -> None:
    with pytest.raises(AssertionError, match="unexpected fixture artifacts"):
        _ = run_workflow(Workflow.COMMIT, _STOP, initial={"commit": "old@stale"})
