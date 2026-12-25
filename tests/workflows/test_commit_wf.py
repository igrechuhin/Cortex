"""Exercise the published Commit Workflow control flow with stub agents."""

import json

import pytest

from cortex.core.phase_outcomes import PhaseStatus
from cortex.tools.session.phase_contracts import validate_result
from tests.workflows.scenarios import PROMPTS, Call, Trace, Workflow, run_workflow


def candidate(tree: str, *, repair: bool = False) -> Call:
    data: dict[str, object] = {
        "ready": True,
        "tree": tree,
        "snapshot_ref": "checkpoint",
    }
    assert (
        validate_result("commit", "preflight", {"status": "passed", **data})
        is PhaseStatus.COMPLETED
    )
    assert (
        validate_result(
            "commit", "candidate", {"status": "passed", "candidate_tree": tree}
        )
        is PhaseStatus.COMPLETED
    )
    return Call(
        phase="Repair" if repair else "Preparation",
        prompt="First Blocker Repair" if repair else "Checkpoint first",
        reply=data,
    )


def checks(tree: str, reply: dict[str, object]) -> Call:
    return Call(phase="Checks", prompt=f"prepared stage tree {tree}.", reply=reply)


def _failure(tree: str, name: str) -> Call:
    return checks(
        tree,
        {
            "first_blocking_check": name,
            "error": f"{name} failed",
            "repairable": True,
        },
    )


def _cleanup() -> Call:
    return Call(phase="Cleanup", prompt="Verify the local commit", reply={})


@pytest.mark.parametrize(
    "blocker", ["format", "synapse_lint", "markdown", "build_parity", "tests"]
)
def test_repair_restarts_the_public_pass_and_commits_once(blocker: str) -> None:
    trace = run_workflow(
        Workflow.COMMIT,
        candidate("tree-a"),
        _failure("tree-a", blocker),
        candidate("tree-b", repair=True),
        checks("tree-b", {"commit_sha": "commit", "committed_tree": "tree-b"}),
        _cleanup(),
        expected={"commit": "commit@tree-b"},
    )

    assert trace.outcome["success"] is True
    assert trace.outcome["attempts"] == 2
    assert trace.phases == ["Preparation", "Checks", "Repair", "Checks", "Cleanup"]
    assert "tree-a" in trace.requests[1].prompt and "tree-b" in trace.requests[3].prompt
    assert f"{blocker} failed" in trace.requests[2].prompt
    assert all("push" not in phase.lower() for phase in trace.phases)


def successful_commit() -> Trace:
    """Use only scripted preparation, checks and cleanup."""
    return run_workflow(
        Workflow.COMMIT,
        candidate("tree-a"),
        checks("tree-a", {"commit_sha": "sha", "committed_tree": "tree-a"}),
        _cleanup(),
        expected={"commit": "sha@tree-a"},
    )


def test_green_attempt_needs_no_extra_pass() -> None:
    trace = successful_commit()
    assert trace.outcome["success"] is True
    assert trace.phases == ["Preparation", "Checks", "Cleanup"]


def test_no_progress_stops_before_another_pass() -> None:
    trace = run_workflow(
        Workflow.COMMIT,
        candidate("tree-a"),
        _failure("tree-a", "format"),
        candidate("tree-a", repair=True),
    )
    assert trace.outcome["success"] is False
    assert trace.outcome["error"] == "format failed"
    assert trace.phases == ["Preparation", "Checks", "Repair"]


def test_cycle_stops_before_another_pass() -> None:
    trace = run_workflow(
        Workflow.COMMIT,
        candidate("tree-a"),
        _failure("tree-a", "format"),
        candidate("tree-b", repair=True),
        _failure("tree-b", "docs"),
        candidate("tree-a", repair=True),
    )
    assert trace.outcome["success"] is False
    assert trace.outcome["error"] == "docs failed"
    assert trace.phases.count("Checks") == 2


def test_distinct_repairs_stop_at_the_attempt_budget() -> None:
    trace = run_workflow(
        Workflow.COMMIT,
        candidate("tree-a"),
        _failure("tree-a", "format"),
        candidate("tree-b", repair=True),
        _failure("tree-b", "docs"),
        candidate("tree-c", repair=True),
        _failure("tree-c", "tests"),
    )
    assert trace.outcome["success"] is False
    assert trace.outcome["attempts"] == 3
    assert trace.outcome["error"] == "tests failed"


@pytest.mark.parametrize(
    "response",
    [
        {
            "first_blocking_check": "synapse_lint",
            "error": "synapse_lint failed",
            "repairable": False,
        },
        {"error": "proof became stale"},
        {"commit_sha": "untrusted", "committed_tree": "different"},
    ],
)
def test_unrepairable_or_drifting_result_is_never_successful(
    response: dict[str, object],
) -> None:
    trace = run_workflow(
        Workflow.COMMIT, candidate("tree-a"), checks("tree-a", response)
    )
    assert trace.outcome["success"] is False
    assert trace.phases == ["Preparation", "Checks"]


def test_checkpoint_is_required_before_any_checks() -> None:
    trace = run_workflow(
        Workflow.COMMIT,
        Call(
            phase="Preparation",
            prompt="Checkpoint first",
            reply={"ready": True, "tree": "tree-a"},
        ),
    )
    assert trace.outcome["success"] is False
    assert trace.phases == ["Preparation"]


def test_manifest_points_to_public_commit_workflow() -> None:
    manifest = json.loads((PROMPTS / "prompts-manifest.json").read_text())
    matching = [
        prompt
        for category in manifest["categories"].values()
        for prompt in category["prompts"]
        if prompt["file"] == "commit.md"
    ]
    assert len(matching) == 1
    assert matching[0]["superseded_by"] == "commit.wf.js"
