"""Waiting is a run-local eligibility condition, separate from plan blockers."""

import json
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock

import pytest

from cortex.core import artifact_graph
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.experience import decision_authority
from cortex.experience.decision_store import decision_transaction
from cortex.tools.plans import plan_graph
from cortex.tools.plans.plan import plan
from cortex.tools.session import start_tools, workflow_preview
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from tests.tools.pipeline_handoff_test_support import (
    patch_pipeline_handoff_project_root,
)


def seed_queue_plans(root: Path) -> Path:
    plans = get_cortex_path(root, CortexResourceType.PLANS)
    roadmap = get_cortex_path(root, CortexResourceType.MEMORY_BANK) / "roadmap.md"
    plans.mkdir(parents=True, exist_ok=True)
    roadmap.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Roadmap", "", "## Active Work (in progress)", ""]
    for slug in ["review", "child", "held", "free", "later"]:
        path = plans / f"{slug}.md"
        status = "READY" if slug == "free" else "PENDING"
        deps = "[review]" if slug == "child" else "[]"
        body = (
            f"---\ntitle: {slug}\nstatus: {status}\nexecution: agent\n"
            f"depends_on: {deps}\n---\n\n# {slug}\n"
        )
        _ = path.write_text(body)
        rel = path.relative_to(root)
        lines.append(f"- **{slug}** - {status} - Test a decision. Plan: {rel}")
    _ = roadmap.write_text("\n".join(lines) + "\n")
    return roadmap


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path.resolve()
    _ = seed_queue_plans(root)
    held = get_cortex_path(root, CortexResourceType.PLANS) / "held.md"
    monkeypatch.setenv("CORTEX_PIPELINE_SESSION_ID", "queue")
    monkeypatch.setenv("CORTEX_EXPERIENCE_RECORDING", "1")
    monkeypatch.setenv("XDG_STATE_HOME", str(root / "state"))
    patch_pipeline_handoff_project_root(monkeypatch, root)
    resolver = AsyncMock(return_value=root)
    monkeypatch.setattr(plan_graph, "get_or_resolve_project_root", resolver)
    monkeypatch.setattr(workflow_preview, "resolve_project_root_passively", resolver)
    monkeypatch.setattr(
        artifact_graph, "read_operator_plan_holds", lambda: {str(held): "owned"}
    )
    return root


async def _handoff(
    operation: str, data: object = None, phase: str | None = None
) -> dict[str, object]:
    raw = await pipeline_handoff(operation, "implement", phase, data)
    return cast(dict[str, object], json.loads(raw))


def selection_payload(root: Path) -> dict[str, str]:
    path = get_cortex_path(root, CortexResourceType.PLANS) / "review.md"
    return {
        "status": "passed",
        "selected_step": "review",
        "plan_file": str(path.relative_to(root)),
        "scope": "plan:review",
    }


def wait_payload(run_id: str) -> dict[str, object]:
    return {
        "command": "wait",
        "run_id": run_id,
        "action": "review",
        "scope": "plan:review",
        "approve_phase": "review",
        "revision_phase": "code",
        "inputs": {"expires_at": "2099-01-01T00:00:00Z"},
    }


async def _suspend(root: Path, *, with_plan: bool = True) -> dict[str, object]:
    run = await _handoff("init")
    payload = selection_payload(root)
    if not with_plan:
        _ = payload.pop("plan_file")
    selection = await _handoff("write", payload, "select")
    assert selection["status"] == "ok", selection
    wait = wait_payload(str(run["run_id"]))
    gate = await _handoff("decision", wait)
    assert gate["status"] == "ok", gate
    return {**gate, "run_id": run["run_id"]}


async def _graph(slug: str | None = None) -> plan_graph.PlanGraphResult:
    result = await plan(operation="graph", slug=slug)
    return plan_graph.PlanGraphResult.model_validate_json(result)


async def _hint(root: Path) -> str | None:
    roadmap = get_cortex_path(root, CortexResourceType.MEMORY_BANK) / "roadmap.md"
    _, hint = await start_tools.extract_next_work_item(roadmap.read_text(), root)
    return Path(hint).stem if hint else None


@pytest.mark.parametrize("with_plan", [True, False])
async def test_wait_does_not_block_independent_work(
    workspace: Path, with_plan: bool
) -> None:
    plans = get_cortex_path(workspace, CortexResourceType.PLANS)
    before = {path: path.read_bytes() for path in plans.iterdir()}
    ordinary = await _graph()
    assert ordinary.do_candidates == ["review", "free", "later"]

    _ = await _suspend(workspace, with_plan=with_plan)
    waiting = await _graph()

    assert waiting.ready == ordinary.ready
    assert waiting.blocked == {"child": ["review"], "held": []}
    assert waiting.operator_holds == {"held": "owned"}
    assert waiting.waiting_for_decision == ["review"]
    assert waiting.do_candidates == ["free", "later"]
    assert (await _handoff("preview"))["selected_plan"] == "free"
    assert await _hint(workspace) == "free"
    assert before == {path: path.read_bytes() for path in plans.iterdir()}


async def test_explicit_and_sticky_selection(workspace: Path) -> None:
    path = get_cortex_path(workspace, CortexResourceType.PLANS) / "later.md"
    _ = path.write_text(path.read_text() + "\n## Partial Progress Log\n")
    _ = await _suspend(workspace)

    assert (await _graph()).do_candidates == ["later", "free"]
    assert (await _graph("review")).do_candidates == []
    assert (await _graph("free")).do_candidates == ["free"]
    assert await _hint(workspace) == "later"
    roadmap = get_cortex_path(workspace, CortexResourceType.MEMORY_BANK) / "roadmap.md"
    named = await start_tools.extract_next_work_item(
        roadmap.read_text(), workspace, plan_slug="review"
    )
    assert named == (None, None)
    preview = await _handoff("preview", {"plan_slug": "review"})
    assert preview["selected_plan"] is None
    assert "Waiting for an operator decision" in str(preview)
    free = await _handoff("preview", {"plan_slug": "free"})
    assert free["selected_plan"] == "free"


async def test_wait_resolves_only_after_dispatch(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = await _suspend(workspace)
    key = gate["request_id"]
    row = {
        "request_id": key,
        "request_digest": gate["request_digest"],
        "responder": "fixture",
        "kind": "system",
        "verdict": "approve",
        "project_root": str(workspace),
        "expires_at": "2099-01-01T00:00:00Z",
    }

    def trusted(_path: Path) -> bytes:
        return json.dumps([row]).encode()

    monkeypatch.setattr(decision_authority, "read_administrator_policy", trusted)
    submit = {"command": "submit", "subject": gate["subject"], "request_id": key}
    answered = await _handoff("decision", submit)
    assert answered["state"] == "answered"
    assert await _hint(workspace) == "free"

    resume = {"command": "continue", "run_id": gate["run_id"], "request_id": key}
    assert (await _handoff("decision", resume))["dispatched"]
    assert (await _graph()).do_candidates[0] == await _hint(workspace) == "review"


async def test_broken_gate_evidence_does_not_select(workspace: Path) -> None:
    _ = await _suspend(workspace)
    with decision_transaction(workspace) as db:
        _ = db.execute("UPDATE decision_requests SET checksum='changed'")

    assert (await _graph()).status == "error"
    assert (await _handoff("preview"))["status"] == "unavailable"


async def test_registered_locks_are_preserved(
    workspace: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ = await _suspend(workspace)
    monkeypatch.setattr(
        start_tools, "_check_task_available_safe", AsyncMock(return_value=False)
    )
    assert await _hint(workspace) is None
