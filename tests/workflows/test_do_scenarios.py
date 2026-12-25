"""Execute selection, implementation and disposition with the real Do script."""

import pytest

from cortex.core.phase_outcomes import PhaseStatus
from cortex.tools.session.phase_contracts import validate_result
from tests.workflows.scenarios import Call, Trace, Workflow, run_workflow

_ACTIVE = {"roadmap": "Example", "plan": "active"}
_PHASES = [
    "Selection",
    "Implementation",
    "Review Gate",
    "Finalize",
    "Verify",
    "Fix",
    "Cleanup",
    "Post-Prompt Hook",
]


def _call(phase: str, prompt: str, reply: dict[str, object]) -> Call:
    return Call(phase=phase, agent_type="implement-code", prompt=prompt, reply=reply)


def _selection() -> Call:
    reply: dict[str, object] = {
        "status": "complete",
        "selected_step": "Example",
        "selection_source": "roadmap_priority",
        "plan_file": "example.md",
    }
    assert validate_result("implement", "select", reply) is PhaseStatus.COMPLETED
    return _call("Selection", "Run Selection", reply)


def _implementation(attempt: int, complete: bool) -> Call:
    reply: dict[str, object] = {
        "status": "passed",
        "files_changed": ["example.py"],
        "subtask": f"change {attempt}",
        "step_fully_complete": complete,
        "needs_review": True,
        "coverage": 0.98,
    }
    expected = PhaseStatus.COMPLETED if complete else PhaseStatus.RUNNING
    assert validate_result("implement", "code", reply) is expected
    return _call(
        "Implementation", f"Implement next subtask (attempt {attempt}/5)", reply
    )


def _review(gaps: list[str]) -> Call:
    outcome = "gaps_found" if gaps else "no_gaps"
    evidence: dict[str, object] = {
        "status": "complete",
        "review_outcome": outcome,
        "gaps": gaps,
    }
    expected = PhaseStatus.FAILED if gaps else PhaseStatus.COMPLETED
    assert validate_result("implement", "review", evidence) is expected
    return _call("Review Gate", "Run Review Gate", {"outcome": outcome, "gaps": gaps})


def _finalize(disposition: str) -> Call:
    reply: dict[str, object] = {
        "status": "complete",
        "completion_outcome": disposition,
        "plan_file": "updated",
        "roadmap_entry": "kept",
        "memory_bank_updated": True,
    }
    assert validate_result("implement", "finalize", reply) is PhaseStatus.RUNNING
    return _call("Finalize", "Partial/reopened path", reply)


def _tail() -> list[Call]:
    verify: dict[str, object] = {
        "status": "passed",
        "roadmap_check": "passed",
        "progress_check": "passed",
    }
    fix: dict[str, object] = {
        "status": "passed",
        "quality_passed": True,
        "tests_passed": True,
        "docs_passed": True,
    }
    assert validate_result("implement", "verify", verify) is PhaseStatus.COMPLETED
    assert validate_result("implement", "fix", fix) is PhaseStatus.COMPLETED
    return [
        _call("Verify", "Run Verify", verify),
        _call("Fix", "Run Fix", fix),
        _call("Cleanup", "Run Cleanup", {"cleared": True}),
        _call("Post-Prompt Hook", "Run post-prompt", {"hook_ran": True}),
    ]


@pytest.mark.parametrize("source", ["blocked", "roadmap_priority"])
def test_blocked_selection_never_invokes_implementation(source: str) -> None:
    reply: dict[str, object] = {
        "status": "blocked",
        "selection_source": source,
        "selected_step": "",
        "error": "Unmet dependency",
    }
    assert validate_result("implement", "select", reply) is PhaseStatus.FAILED

    trace = run_workflow(
        Workflow.DO,
        _call("Selection", "Run Selection", reply),
        initial=_ACTIVE,
        expected=_ACTIVE,
    )

    assert trace.outcome == {
        "success": False,
        "phase": "selection",
        "reason": "blocked",
        "error": "Unmet dependency",
    }
    assert len(trace.requests) == 1


def test_partial_work_exhausts_budget_and_keeps_plan_without_review() -> None:
    attempts = [_implementation(number, False) for number in range(1, 6)]
    expected = {"plan": "pending", "roadmap": "Example", "progress": "partial"}

    trace = run_workflow(
        Workflow.DO,
        _selection(),
        *attempts,
        _finalize("partial"),
        *_tail(),
        phases=_PHASES,
        initial=_ACTIVE,
        expected=expected,
    )

    assert trace.outcome["impl_iterations"] == 5
    assert trace.outcome["review_outcome"] == "skipped"
    assert trace.outcome["completion_outcome"] == "partial"
    assert (
        'partial_progress="change 1, change 2, change 3, change 4"'
        in trace.requests[5].prompt
    )
    assert "step_fully_complete=false" in trace.requests[6].prompt
    assert all("Run Review Gate" not in request.prompt for request in trace.requests)


def test_review_gaps_reopen_the_same_plan_without_completion() -> None:
    expected = {
        "plan": "pending",
        "roadmap": "Example",
        "progress": "reopened_with_gaps",
        "gaps": '["missing evidence"]',
    }

    trace = run_workflow(
        Workflow.DO,
        _selection(),
        _implementation(1, True),
        _review(["missing evidence"]),
        _finalize("reopened_with_gaps"),
        *_tail(),
        initial=_ACTIVE,
        expected=expected,
    )

    assert trace.outcome["review_outcome"] == "gaps_found"
    assert trace.outcome["completion_outcome"] == "reopened_with_gaps"
    assert trace.outcome["plan_file"] == "example.md"
    assert "## Review Follow-Up Gaps" in trace.requests[3].prompt
    assert "plan(operation='complete'" not in trace.requests[3].prompt


def test_interrupted_finalization_never_advances_to_verify_or_cleanup() -> None:
    interrupted = Call(
        phase="Finalize",
        prompt="Fully complete path",
        agent_type="implement-code",
        interrupt="disconnected before publication",
    )

    trace = run_workflow(
        Workflow.DO,
        _selection(),
        _implementation(1, True),
        _review([]),
        interrupted,
        interruption="disconnected before publication",
        initial=_ACTIVE,
        expected=_ACTIVE,
    )

    assert trace.phases == _PHASES[:4]
    assert trace.result is None


def successful_do() -> Trace:
    """Run the same clean review for the guide and the regression test."""
    reply: dict[str, object] = {
        "status": "complete",
        "completion_outcome": "completed_no_gaps",
        "plan_file": "archived",
        "roadmap_entry": "removed",
        "memory_bank_updated": True,
    }
    assert validate_result("implement", "finalize", reply) is PhaseStatus.COMPLETED

    trace = run_workflow(
        Workflow.DO,
        _selection(),
        _implementation(1, True),
        _review([]),
        _call("Finalize", "Fully complete path", reply),
        *_tail(),
        initial=_ACTIVE,
        expected={"plan": "archived", "progress": "completed_no_gaps"},
    )

    return trace


def test_clean_review_archives_and_records_completion_once() -> None:
    trace = successful_do()
    assert trace.outcome == {
        "success": True,
        "step": "Example",
        "plan_file": "example.md",
        "completion_outcome": "completed_no_gaps",
        "impl_iterations": 1,
        "files_changed": 1,
        "coverage": 0.98,
        "review_outcome": "no_gaps",
        "fix_passed": True,
        "parallel_execution": False,
    }
