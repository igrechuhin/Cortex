"""Exercise the published Commit Workflow control flow with stub agents."""

import json
import shutil
import subprocess
from typing import TypedDict

import pytest

from tests.integration.conftest import synapse_path

_PROMPTS = synapse_path() / "prompts"

_HARNESS = """
const fs = require("node:fs");
const [path, raw] = process.argv.slice(1);
const replies = JSON.parse(raw);
const phases = [];
const requests = [];
const source = fs.readFileSync(path, "utf8").replace("export const meta", "const meta");
const run = new (Object.getPrototypeOf(async function () {}).constructor)(
  "agent", "phase", "log", source
);
const agent = async (request) => {
  requests.push(request);
  if (replies.length === 0) throw new Error("unexpected agent invocation");
  return replies.shift();
};
run(agent, (name) => phases.push(name), () => {}).then((result) => {
  process.stdout.write(JSON.stringify({result, phases, requests}));
}).catch((error) => {
  process.stderr.write(String(error));
  process.exitCode = 1;
});
"""


class _Trace(TypedDict):
    result: dict[str, object]
    phases: list[str]
    requests: list[str]


def _run_workflow(*answers: dict[str, object]) -> _Trace:
    node = shutil.which("node")
    if node is None:
        pytest.skip(
            "Node is required to execute Workflow scripts (ref: restart-ordered-cortex-commit-checks)"
        )
    process = subprocess.run(
        [node, "-e", _HARNESS, str(_PROMPTS / "commit.wf.js"), json.dumps(answers)],
        check=True,
        text=True,
        capture_output=True,
        timeout=10,
    )
    result: _Trace = json.loads(process.stdout)
    return result


def _candidate(tree: str) -> dict[str, object]:
    return {"ready": True, "tree": tree, "snapshot_ref": "checkpoint"}


def _failure(name: str, repairable: bool = True) -> dict[str, object]:
    return {
        "first_blocking_check": name,
        "error": f"{name} failed",
        "repairable": repairable,
    }


@pytest.mark.parametrize(
    "blocker", ["format", "synapse_lint", "markdown", "build_parity", "tests"]
)
def test_repair_restarts_the_public_pass_and_commits_once(blocker: str) -> None:
    trace = _run_workflow(
        _candidate("tree-a"),
        _failure(blocker),
        _candidate("tree-b"),
        {"commit_sha": "commit", "committed_tree": "tree-b"},
        {},
    )

    assert trace["result"]["success"] is True
    assert trace["result"]["attempts"] == 2
    assert trace["phases"] == ["Preparation", "Checks", "Repair", "Checks", "Cleanup"]
    assert "tree-a" in trace["requests"][1] and "tree-b" in trace["requests"][3]
    assert f"{blocker} failed" in trace["requests"][2]
    assert all("push" not in phase.lower() for phase in trace["phases"])


def test_green_attempt_needs_no_extra_pass() -> None:
    trace = _run_workflow(
        _candidate("tree-a"), {"commit_sha": "sha", "committed_tree": "tree-a"}, {}
    )
    assert trace["result"]["success"] is True
    assert trace["phases"] == ["Preparation", "Checks", "Cleanup"]


def test_no_progress_stops_before_another_pass() -> None:
    trace = _run_workflow(
        _candidate("tree-a"), _failure("format"), _candidate("tree-a")
    )
    assert trace["result"]["success"] is False
    assert trace["result"]["error"] == "format failed"
    assert trace["phases"] == ["Preparation", "Checks", "Repair"]


def test_cycle_stops_before_another_pass() -> None:
    trace = _run_workflow(
        _candidate("tree-a"),
        _failure("format"),
        _candidate("tree-b"),
        _failure("docs"),
        _candidate("tree-a"),
    )
    assert trace["result"]["success"] is False
    assert trace["result"]["error"] == "docs failed"
    assert trace["phases"].count("Checks") == 2


def test_distinct_repairs_stop_at_the_attempt_budget() -> None:
    trace = _run_workflow(
        _candidate("tree-a"),
        _failure("format"),
        _candidate("tree-b"),
        _failure("docs"),
        _candidate("tree-c"),
        _failure("tests"),
    )
    assert trace["result"]["success"] is False
    assert trace["result"]["attempts"] == 3
    assert trace["result"]["error"] == "tests failed"


@pytest.mark.parametrize(
    "response",
    [
        _failure("synapse_lint", repairable=False),
        {"error": "proof became stale"},
        {"commit_sha": "untrusted", "committed_tree": "different"},
    ],
)
def test_unrepairable_or_drifting_result_is_never_successful(
    response: dict[str, object],
) -> None:
    trace = _run_workflow(_candidate("tree-a"), response)
    assert trace["result"]["success"] is False
    assert trace["phases"] == ["Preparation", "Checks"]


def test_checkpoint_is_required_before_any_checks() -> None:
    trace = _run_workflow({"ready": True, "tree": "tree-a"})
    assert trace["result"]["success"] is False
    assert trace["phases"] == ["Preparation"]


def test_manifest_points_to_public_commit_workflow() -> None:
    manifest = json.loads((_PROMPTS / "prompts-manifest.json").read_text())
    matching = [
        prompt
        for category in manifest["categories"].values()
        for prompt in category["prompts"]
        if prompt["file"] == "commit.md"
    ]
    assert len(matching) == 1
    assert matching[0]["superseded_by"] == "commit.wf.js"
