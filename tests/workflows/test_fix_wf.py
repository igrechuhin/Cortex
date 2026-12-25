"""Exercise the published Fix Workflow with deterministic tool evidence."""

import json

import pytest

from cortex.core.phase_outcomes import PhaseStatus
from cortex.tools.session.phase_contracts import validate_result
from tests.workflows.scenarios import PROMPTS, Call, Workflow, run_workflow


def _inputs(
    version: str = "a", scope: str = "source_changed", *, after: str = "Checks"
) -> Call:
    return Call(
        phase=after,
        probe=True,
        prompt='Use fix.md Input Scope in "the superproject"',
        reply={"fingerprint": version, "change_scope": scope},
    )


def _diagnosis(
    target: str = "all", scope: str = "source_changed", *, nested: bool = False
) -> Call:
    reply: dict[str, object] = {
        "fingerprint": "a",
        "change_scope": scope,
        "target": target,
        "mcp_available": True,
    }
    if nested:
        reply["dirty_submodules"] = ["submodule"]
    targets = ["coverage", "quality", "tests", "docs"] if target == "all" else [target]
    assert (
        validate_result(
            "fix", "diagnosis", {"status": "passed", "targets": targets, **reply}
        )
        is PhaseStatus.COMPLETED
    )
    return Call(phase="Diagnosis", prompt="fix.md Diagnosis", reply=reply)


def _gate(evidence: dict[str, object]) -> Call:
    expected = {
        "success": PhaseStatus.COMPLETED,
        "running": PhaseStatus.RUNNING,
        "error": PhaseStatus.FAILED,
    }
    assert (
        validate_result("fix", "quality", evidence) is expected[str(evidence["status"])]
    )
    return Call(phase="Checks", prompt="fix.md Ordered Verification", reply=evidence)


def _repair(agent: str, file: str = "file") -> Call:
    return Call(
        phase="Repair",
        prompt="fix.md First Blocker Repair",
        agent_type=agent,
        reply={"changed_files": [file]},
    )


def _cleanup() -> Call:
    return Call(phase="Cleanup", prompt="fix-idle", reply={})


def _source_pass(
    *, docs: bool = True, coverage: float | None = 0.94, measures: bool = True
) -> dict[str, object]:
    checks = ["format", "synapse_format", "synapse_lint", "markdown", "static_parity"]
    if docs:
        checks.append("docs")
    checks.extend(["type_check", "build_parity", "tests"])
    return {
        "status": "success",
        "preflight_passed": True,
        "checks_performed": checks,
        "full_suite_validated": True,
        "coverage_supported": measures,
        "coverage_threshold": 0.90,
        "tests": {
            "success": True,
            "tests_run": 10,
            "tests_failed": 0,
            "coverage": coverage,
            "execution_uncertain": False,
        },
    }


def _markdown_pass(docs: bool) -> dict[str, object]:
    checks = ["markdown", "docs"] if docs else ["markdown"]
    return {"status": "success", "preflight_passed": True, "checks_performed": checks}


def _failure(check: str, checks: list[str]) -> dict[str, object]:
    return {
        "status": "error",
        "first_blocking_check": check,
        "checks_performed": checks,
        "error": f"{check} diagnostic",
    }


@pytest.mark.parametrize(
    ("target", "scope", "mode"),
    [
        ("all", "source_changed", "ordered-all"),
        ("all", "mixed", "ordered-all"),
        ("quality", "source_changed", "ordered-full"),
        ("tests", "source_changed", "ordered-full"),
        ("coverage", "source_changed", "ordered-full"),
        ("docs", "source_changed", "ordered-docs"),
        ("all", "markdown_only", "ordered-docs"),
        ("quality", "markdown_only", "markdown-only"),
    ],
)
def test_successful_targets_verify_once_without_side_effects(
    target: str, scope: str, mode: str
) -> None:
    source = mode in {"ordered-all", "ordered-full"}
    gate = (
        _source_pass(docs=mode == "ordered-all")
        if source
        else _markdown_pass(docs=mode == "ordered-docs")
    )

    trace = run_workflow(
        Workflow.FIX,
        _diagnosis(target, scope),
        _gate(gate),
        _inputs(scope=scope),
        _cleanup(),
    )

    assert trace.outcome["success"] is True
    assert trace.outcome["gate_starts"] == 1
    assert trace.outcome["test_checks"] == int(source)
    assert trace.outcome["build_parity_checks"] == int(source)
    assert trace.outcome["type_checks"] == int(source)
    assert trace.outcome["coverage_status"] == (
        "measured" if source else "not_applicable"
    )
    assert mode in str(trace.requests[1].prompt)
    assert trace.phases == ["Diagnosis", "Checks", "Cleanup"]
    assert "fix-idle" in str(trace.requests[-1].prompt)
    assert all(
        "push" not in phase.lower() and "commit" not in phase.lower()
        for phase in trace.phases
    )


@pytest.mark.parametrize("target", ["tests", "coverage"])
def test_markdown_does_not_claim_unmeasured_source_target(target: str) -> None:
    trace = run_workflow(Workflow.FIX, _diagnosis(target, "markdown_only"), _cleanup())

    assert trace.outcome["success"] is True
    assert trace.outcome["target_status"] == "not_applicable"
    assert trace.outcome["coverage_status"] == "not_applicable"
    assert trace.outcome["gate_starts"] == 0


@pytest.mark.parametrize(
    ("check", "phases", "agent_type", "test_runs"),
    [
        ("synapse_lint", ["format", "synapse_lint"], "fix-quality", 1),
        ("docs", ["format", "markdown", "docs"], "fix-docs", 1),
        (
            "tests",
            ["format", "markdown", "docs", "type_check", "build_parity", "tests"],
            "fix-tests",
            2,
        ),
    ],
)
def test_first_blocker_repair_restarts_the_same_public_scope(
    check: str, phases: list[str], agent_type: str, test_runs: int
) -> None:
    trace = run_workflow(
        Workflow.FIX,
        _diagnosis(),
        _gate(_failure(check, phases)),
        _repair(agent_type),
        _inputs("b", after="Repair"),
        _gate(_source_pass()),
        _inputs("b"),
        _cleanup(),
        expected={"file": "repaired"},
    )

    assert trace.outcome["success"] is True
    assert trace.outcome["gate_starts"] == 2
    assert trace.outcome["repairs"] == 1
    assert trace.outcome["test_checks"] == test_runs
    assert trace.phases == ["Diagnosis", "Checks", "Repair", "Checks", "Cleanup"]
    assert trace.requests[2].agent_type == agent_type
    assert '"repair_only":true' in str(trace.requests[2].prompt)
    assert "Do not start a gate, build, or suite" in str(trace.requests[2].prompt)


def test_markdown_repair_never_starts_expensive_checks() -> None:
    trace = run_workflow(
        Workflow.FIX,
        _diagnosis("all", "markdown_only"),
        _gate(_failure("markdown", ["markdown"])),
        _repair("fix-quality", "guide.md"),
        _inputs("fixed", "markdown_only", after="Repair"),
        _gate(_markdown_pass(True)),
        _inputs("fixed", "markdown_only"),
        _cleanup(),
        expected={"guide.md": "repaired"},
    )

    assert trace.outcome["success"] is True
    assert trace.outcome["gate_starts"] == 2
    assert (
        trace.outcome["test_checks"]
        == trace.outcome["type_checks"]
        == trace.outcome["build_parity_checks"]
        == 0
    )


def test_waiting_receipt_can_never_trigger_repair_or_duplicate_worker() -> None:
    trace = run_workflow(
        Workflow.FIX,
        _diagnosis(),
        _gate({"status": "running", "job_id": "owned", "result_file": "receipt"}),
    )

    assert trace.outcome["pending_gate"] is True
    assert trace.outcome["job_id"] == "owned"
    assert trace.outcome["gate_starts"] == 1
    assert trace.outcome["repairs"] == 0
    assert "same native connection" in str(trace.requests[1].prompt)
    assert trace.phases == ["Diagnosis", "Checks"]


@pytest.mark.parametrize("target", ["quality", "tests"])
def test_standalone_source_targets_redirect_measured_coverage_shortfall(
    target: str,
) -> None:
    trace = run_workflow(
        Workflow.FIX, _diagnosis(target), _gate(_source_pass(docs=False, coverage=0.80))
    )

    assert trace.outcome["success"] is False
    assert trace.outcome["gate_starts"] == 1
    assert trace.outcome["repairs"] == 0
    assert "Run Cortex Fix for coverage" in str(trace.outcome["error"])


@pytest.mark.parametrize("target", ["all", "coverage"])
def test_coverage_shortfall_uses_measured_targeted_repair(target: str) -> None:
    includes_docs = target == "all"
    trace = run_workflow(
        Workflow.FIX,
        _diagnosis(target),
        _gate(_source_pass(docs=includes_docs, coverage=0.80)),
        _repair("fix-coverage", "tests/unit/test_new.py"),
        _inputs("b", after="Repair"),
        _gate(_source_pass(docs=includes_docs, coverage=0.93)),
        _inputs("b"),
        _cleanup(),
        expected={"tests/unit/test_new.py": "repaired"},
    )

    assert trace.outcome["success"] is True
    assert trace.outcome["gate_starts"] == 2
    assert trace.outcome["coverage"] == 0.93
    assert trace.outcome["coverage_threshold"] == 0.90
    assert trace.requests[2].agent_type == "fix-coverage"


@pytest.mark.parametrize(
    ("target", "measures", "expected"),
    [
        ("coverage", False, False),
        ("all", True, False),
        ("all", False, True),
        ("tests", False, True),
    ],
)
def test_unmeasured_coverage_is_never_reported_as_green(
    target: str, measures: bool, expected: bool
) -> None:
    args = [
        _diagnosis(target),
        _gate(_source_pass(docs=target == "all", coverage=None, measures=measures)),
    ]
    if expected:
        args.extend([_inputs(), _cleanup()])

    result = run_workflow(Workflow.FIX, *args).outcome

    assert result["success"] is expected
    assert result.get("coverage_status") != "measured"
    assert result["repairs"] == 0


def test_success_without_completed_suite_evidence_is_blocking() -> None:
    trace = run_workflow(
        Workflow.FIX,
        _diagnosis(),
        _gate({**_source_pass(), "full_suite_validated": False}),
    )
    assert trace.outcome["success"] is False


def test_cycle_stops_before_running_a_redundant_pass() -> None:
    blocker = _gate(_failure("format", ["format"]))
    trace = run_workflow(
        Workflow.FIX,
        _diagnosis(),
        blocker,
        _repair("fix-quality"),
        _inputs("b", after="Repair"),
        blocker,
        _repair("fix-quality"),
        _inputs(after="Repair"),
        expected={"file": "repaired"},
    )

    assert trace.outcome["success"] is False
    assert trace.outcome["gate_starts"] == 2
    assert "previously checked" in str(trace.outcome["progress_error"])


def test_unchanged_input_stops_after_first_repair() -> None:
    trace = run_workflow(
        Workflow.FIX,
        _diagnosis(),
        _gate(_failure("format", ["format"])),
        _repair("fix-quality"),
        _inputs(after="Repair"),
        expected={"file": "repaired"},
    )

    assert trace.outcome["success"] is False
    assert trace.outcome["gate_starts"] == 1
    assert "unchanged" in str(trace.outcome["progress_error"])


def test_distinct_repairs_still_obey_the_attempt_budget() -> None:
    blocker = _gate(_failure("format", ["format"]))
    trace = run_workflow(
        Workflow.FIX,
        _diagnosis(),
        blocker,
        _repair("fix-quality"),
        _inputs("b", after="Repair"),
        blocker,
        _repair("fix-quality"),
        _inputs("c", after="Repair"),
        blocker,
        expected={"file": "repaired"},
    )

    assert trace.outcome["exhausted"] is True
    assert trace.outcome["gate_starts"] == 3
    assert trace.outcome["repairs"] == 2


def test_drift_requires_fresh_complete_proof() -> None:
    trace = run_workflow(
        Workflow.FIX,
        _diagnosis(),
        _gate(_source_pass()),
        _inputs("b"),
        _gate(_source_pass()),
        _inputs("b"),
        _cleanup(),
    )

    assert trace.outcome["success"] is True
    assert trace.outcome["test_checks"] == 2
    assert trace.outcome["repairs"] == 0


def test_unsafe_submodule_binding_stops_before_superproject_checks() -> None:
    trace = run_workflow(
        Workflow.FIX,
        _diagnosis(nested=True),
        Call(
            phase="Diagnosis",
            probe=True,
            prompt='Use fix.md Input Scope in "submodule"',
            reply={"error": "No native Cortex binding for submodule"},
        ),
    )

    assert trace.outcome["success"] is False
    assert trace.outcome["submodule"] == "submodule"
    assert trace.outcome["error"] == "No native Cortex binding for submodule"
    assert trace.outcome["gate_starts"] == 0


def test_manifest_points_to_public_fix_workflow() -> None:
    manifest = json.loads((PROMPTS / "prompts-manifest.json").read_text())
    entries = [
        prompt
        for category in manifest["categories"].values()
        for prompt in category["prompts"]
        if prompt["file"] == "fix.md"
    ]
    assert len(entries) == 1
    assert entries[0]["superseded_by"] == "fix.wf.js"


@pytest.mark.parametrize(
    "tests",
    [
        {},
        {
            "success": True,
            "tests_run": 1,
            "tests_failed": 0,
            "execution_uncertain": True,
        },
        {
            "success": True,
            "tests_run": 0,
            "tests_failed": 0,
            "execution_uncertain": False,
        },
    ],
)
def test_malformed_suite_evidence_cannot_reach_cleanup(
    tests: dict[str, object],
) -> None:
    gate = _source_pass()
    gate["tests"] = tests

    trace = run_workflow(Workflow.FIX, _diagnosis(), _gate(gate))

    assert trace.outcome["success"] is False
    assert trace.outcome["repairs"] == 0
    assert trace.phases == ["Diagnosis", "Checks"]
