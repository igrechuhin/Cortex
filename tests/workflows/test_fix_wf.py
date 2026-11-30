"""Exercise the published Fix Workflow with deterministic tool evidence."""

import json
import shutil
import subprocess
from typing import TypedDict

import pytest

from tests.integration.conftest import synapse_path

_PROMPTS = synapse_path() / "prompts"

_HARNESS = """
const [workflow, raw] = process.argv.slice(1);
const replies = JSON.parse(raw);
const phases = [];
const requests = [];
const source = workflow.replace("export const meta", "const meta");
const run = new (Object.getPrototypeOf(async function () {}).constructor)(
  "agent", "phase", "log", source
);
const agent = async (request, options) => {
  requests.push({prompt: request, agent_type: options?.agentType ?? null});
  if (!replies.length) throw new Error("unexpected agent invocation: " + request);
  return replies.shift();
};
run(agent, (name) => phases.push(name), () => {}).then((result) => {
  if (replies.length) throw new Error("unconsumed stub replies");
  process.stdout.write(JSON.stringify({result, phases, requests}));
}).catch((error) => {
  process.stderr.write(String(error));
  process.exitCode = 1;
});
"""


class _Trace(TypedDict):
    result: dict[str, object]
    phases: list[str]
    requests: list[dict[str, object]]


def _run(*replies: dict[str, object]) -> _Trace:
    node = shutil.which("node")
    if node is None:
        pytest.skip(
            "Node is required for the Fix Workflow (ref: restart-scoped-cortex-fix-checks)"
        )
    workflow = (_PROMPTS / "fix.wf.js").read_text(encoding="utf-8")
    result = subprocess.run(
        [node, "-e", _HARNESS, workflow, json.dumps(replies)],
        cwd=_PROMPTS,
        check=False,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert result.returncode == 0, result.stderr
    trace: _Trace = json.loads(result.stdout)
    return trace


def _inputs(version: str = "a", scope: str = "source_changed") -> dict[str, object]:
    return {"fingerprint": version, "change_scope": scope}


def _diagnosis(target: str = "all", scope: str = "source_changed") -> dict[str, object]:
    return {**_inputs(scope=scope), "target": target, "mcp_available": True}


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

    trace = _run(_diagnosis(target, scope), gate, _inputs(scope=scope), {})

    assert trace["result"]["success"] is True
    assert trace["result"]["gate_starts"] == 1
    assert trace["result"]["test_checks"] == int(source)
    assert trace["result"]["build_parity_checks"] == int(source)
    assert trace["result"]["type_checks"] == int(source)
    assert trace["result"]["coverage_status"] == (
        "measured" if source else "not_applicable"
    )
    assert mode in str(trace["requests"][1]["prompt"])
    assert trace["phases"] == ["Diagnosis", "Checks", "Cleanup"]
    assert "fix-idle" in str(trace["requests"][-1]["prompt"])
    assert all(
        "push" not in phase.lower() and "commit" not in phase.lower()
        for phase in trace["phases"]
    )


@pytest.mark.parametrize("target", ["tests", "coverage"])
def test_markdown_does_not_claim_unmeasured_source_target(target: str) -> None:
    trace = _run(_diagnosis(target, "markdown_only"), {})

    assert trace["result"]["success"] is True
    assert trace["result"]["target_status"] == "not_applicable"
    assert trace["result"]["coverage_status"] == "not_applicable"
    assert trace["result"]["gate_starts"] == 0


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
    trace = _run(
        _diagnosis(),
        _failure(check, phases),
        {"changed_files": ["file"]},
        _inputs("b"),
        _source_pass(),
        _inputs("b"),
        {},
    )

    assert trace["result"]["success"] is True
    assert trace["result"]["gate_starts"] == 2
    assert trace["result"]["repairs"] == 1
    assert trace["result"]["test_checks"] == test_runs
    assert trace["phases"] == ["Diagnosis", "Checks", "Repair", "Checks", "Cleanup"]
    assert trace["requests"][2]["agent_type"] == agent_type
    assert '"repair_only":true' in str(trace["requests"][2]["prompt"])
    assert "Do not start a gate, build, or suite" in str(trace["requests"][2]["prompt"])


def test_markdown_repair_never_starts_expensive_checks() -> None:
    trace = _run(
        _diagnosis("all", "markdown_only"),
        _failure("markdown", ["markdown"]),
        {"changed_files": ["guide.md"]},
        _inputs("fixed", "markdown_only"),
        _markdown_pass(True),
        _inputs("fixed", "markdown_only"),
        {},
    )

    assert trace["result"]["success"] is True
    assert trace["result"]["gate_starts"] == 2
    assert (
        trace["result"]["test_checks"]
        == trace["result"]["type_checks"]
        == trace["result"]["build_parity_checks"]
        == 0
    )


def test_waiting_receipt_can_never_trigger_repair_or_duplicate_worker() -> None:
    trace = _run(
        _diagnosis(), {"status": "running", "job_id": "owned", "result_file": "receipt"}
    )

    assert trace["result"]["pending_gate"] is True
    assert trace["result"]["job_id"] == "owned"
    assert trace["result"]["gate_starts"] == 1
    assert trace["result"]["repairs"] == 0
    assert "same native connection" in str(trace["requests"][1]["prompt"])
    assert trace["phases"] == ["Diagnosis", "Checks"]


@pytest.mark.parametrize("target", ["quality", "tests"])
def test_standalone_source_targets_redirect_measured_coverage_shortfall(
    target: str,
) -> None:
    trace = _run(_diagnosis(target), _source_pass(docs=False, coverage=0.80))

    assert trace["result"]["success"] is False
    assert trace["result"]["gate_starts"] == 1
    assert trace["result"]["repairs"] == 0
    assert "Run Cortex Fix for coverage" in str(trace["result"]["error"])


@pytest.mark.parametrize("target", ["all", "coverage"])
def test_coverage_shortfall_uses_measured_targeted_repair(target: str) -> None:
    includes_docs = target == "all"
    trace = _run(
        _diagnosis(target),
        _source_pass(docs=includes_docs, coverage=0.80),
        {"changed_files": ["tests/unit/test_new.py"]},
        _inputs("b"),
        _source_pass(docs=includes_docs, coverage=0.93),
        _inputs("b"),
        {},
    )

    assert trace["result"]["success"] is True
    assert trace["result"]["gate_starts"] == 2
    assert trace["result"]["coverage"] == 0.93
    assert trace["result"]["coverage_threshold"] == 0.90
    assert trace["requests"][2]["agent_type"] == "fix-coverage"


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
        _source_pass(docs=target == "all", coverage=None, measures=measures),
    ]
    if expected:
        args.extend([_inputs(), {}])

    result = _run(*args)["result"]

    assert result["success"] is expected
    assert result.get("coverage_status") != "measured"
    assert result["repairs"] == 0


def test_success_without_completed_suite_evidence_is_blocking() -> None:
    trace = _run(_diagnosis(), {**_source_pass(), "full_suite_validated": False})
    assert trace["result"]["success"] is False


def test_cycle_stops_before_running_a_redundant_pass() -> None:
    blocker = _failure("format", ["format"])
    trace = _run(
        _diagnosis(),
        blocker,
        {"changed_files": ["file"]},
        _inputs("b"),
        blocker,
        {"changed_files": ["file"]},
        _inputs(),
    )

    assert trace["result"]["success"] is False
    assert trace["result"]["gate_starts"] == 2
    assert "previously checked" in str(trace["result"]["progress_error"])


def test_unchanged_input_stops_after_first_repair() -> None:
    trace = _run(
        _diagnosis(),
        _failure("format", ["format"]),
        {"changed_files": ["file"]},
        _inputs(),
    )

    assert trace["result"]["success"] is False
    assert trace["result"]["gate_starts"] == 1
    assert "unchanged" in str(trace["result"]["progress_error"])


def test_distinct_repairs_still_obey_the_attempt_budget() -> None:
    blocker = _failure("format", ["format"])
    trace = _run(
        _diagnosis(),
        blocker,
        {"changed_files": ["file"]},
        _inputs("b"),
        blocker,
        {"changed_files": ["file"]},
        _inputs("c"),
        blocker,
    )

    assert trace["result"]["exhausted"] is True
    assert trace["result"]["gate_starts"] == 3
    assert trace["result"]["repairs"] == 2


def test_drift_requires_fresh_complete_proof() -> None:
    trace = _run(
        _diagnosis(), _source_pass(), _inputs("b"), _source_pass(), _inputs("b"), {}
    )

    assert trace["result"]["success"] is True
    assert trace["result"]["test_checks"] == 2
    assert trace["result"]["repairs"] == 0


def test_unsafe_submodule_binding_stops_before_superproject_checks() -> None:
    trace = _run(
        {**_diagnosis(), "dirty_submodules": ["submodule"]},
        {"error": "No native Cortex binding for submodule"},
    )

    assert trace["result"]["success"] is False
    assert trace["result"]["submodule"] == "submodule"
    assert trace["result"]["error"] == "No native Cortex binding for submodule"
    assert trace["result"]["gate_starts"] == 0


def test_manifest_points_to_public_fix_workflow() -> None:
    manifest = json.loads((_PROMPTS / "prompts-manifest.json").read_text())
    entries = [
        prompt
        for category in manifest["categories"].values()
        for prompt in category["prompts"]
        if prompt["file"] == "fix.md"
    ]
    assert len(entries) == 1
    assert entries[0]["superseded_by"] == "fix.wf.js"
