"""Verify preview requests stay outside the ordinary tool path."""

import json
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest

from cortex.core.usage_context import get_current_project_root, set_current_project_root
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from cortex.tools.session.workflow_preview import WorkflowPreview


@pytest.fixture()
def workspace(tmp_path: Path) -> Iterator[Path]:
    previous = get_current_project_root()
    set_current_project_root(tmp_path)
    try:
        yield tmp_path
    finally:
        set_current_project_root(previous)


@pytest.mark.parametrize("pipeline", ["implement", "commit"])
async def test_empty_workspace_remains_empty(workspace: Path, pipeline: str) -> None:
    with (
        patch("cortex.core.mcp_stability._run_tool_with_telemetry") as telemetry,
        patch("cortex.core.mcp_stability_usage._resolve_root_and_managers") as managers,
        patch("cortex.tools.session.pipeline_handoff._dispatch_sync") as effects,
    ):
        raw = await pipeline_handoff(operation="preview", pipeline=pipeline)
        result = WorkflowPreview.model_validate_json(raw)

    assert result.status == "ok" and not result.checks
    assert result.workflow_digest in result.text
    assert result.decisions[0].reason in result.text
    assert result.authority in result.text
    assert not list(workspace.iterdir())
    telemetry.assert_not_called()
    managers.assert_not_called()
    effects.assert_not_called()


@pytest.mark.parametrize(
    ("pipeline", "data"),
    [
        ("commit", {"operation": "init"}),
        ("commit", {"scope": "paths"}),
        ("commit", {"scope": "paths", "paths": ["../outside"]}),
        ("commit", {"skips": {"one": "excluded"}}),
        ("implement", {"scope": "all"}),
        ("implement", {"skips": {"one": ""}}),
        ("implement", "{"),
        ("fix", {}),
    ],
)
async def test_preview_refuses_invalid_input(
    workspace: Path, pipeline: str, data: object
) -> None:
    raw = await pipeline_handoff("preview", pipeline, data=data)

    assert json.loads(raw)["status"] in {"error", "unavailable"}
    assert not list(workspace.iterdir())


async def test_preview_rejects_conflicting_phase(workspace: Path) -> None:
    raw = await pipeline_handoff("preview", "commit", phase="checks")

    assert json.loads(raw)["status"] == "error"
    assert not list(workspace.iterdir())


def _seed_selection(root: Path) -> Path:
    from cortex.core.plan_acceptance import seal_new_acceptance_definitions

    plans = root / ".cortex/plans"
    plans.mkdir(parents=True)
    roadmap = root / ".cortex/memory-bank/roadmap.md"
    roadmap.parent.mkdir()
    rows = ["# Roadmap", "## Active Work (in progress)"]
    for slug, attributes in [
        ("owner", "execution: operator"),
        ("waiting", "depends_on: [missing]"),
        ("hold", "execution: agent"),
        ("first", "execution: agent"),
        ("sealed", "acceptance: 1\nacceptance_baseline: pending"),
    ]:
        body = f"---\nstatus: PENDING\n{attributes}\n---\n# {slug}\n"
        if slug == "sealed":
            body += "\n## Success Criteria\n\n- [required] smoke | Run it | Inspect output | Returns success\n"
        _ = (plans / f"{slug}.md").write_text(seal_new_acceptance_definitions(body))
        rows.append(f"- **{slug}** - PENDING - Plan: .cortex/plans/{slug}.md")
    _ = roadmap.write_text("\n".join(rows) + "\n")
    return plans


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file()
    }


async def _selection(
    root: Path, skips: dict[str, str], expected: str | None
) -> WorkflowPreview:
    from cortex.tools.plans.plan_graph import PlanGraphResult, plan_graph_json

    before = _snapshot(root)
    raw = await pipeline_handoff("preview", "implement", data={"skips": skips})
    preview = WorkflowPreview.model_validate_json(raw)
    assert _snapshot(root) == before
    normal = PlanGraphResult.model_validate_json(
        await plan_graph_json(
            None, include_archive=True, skip_content=json.dumps(skips)
        )
    )
    assert preview.selected_plan == next(iter(normal.do_candidates), None) == expected
    assert all(item.reason in preview.text for item in preview.decisions)
    return preview


async def test_real_selection_and_freshness(workspace: Path) -> None:
    plans = _seed_selection(workspace)
    held = {str((plans / "hold.md").resolve()): "Wait for approval"}
    with patch(
        "cortex.core.artifact_graph.read_operator_plan_holds", return_value=held
    ):
        ordinary = await _selection(workspace, {}, "first")
        assert "Operator execution" in ordinary.text
        assert "Waiting for missing" in ordinary.text
        assert "Wait for approval" in ordinary.text
        selected = plans / "sealed.md"
        _ = selected.write_text(selected.read_text() + "\n## Partial Progress Log\n")
        sticky = await _selection(workspace, {}, "sealed")
        assert sticky.workflow_digest != ordinary.workflow_digest
        assert "partial work" in sticky.text and "Returns success" in sticky.text
        skips = {"sealed": "missing fixture"}
        excluded = await _selection(workspace, skips, "first")
        assert "missing fixture" in excluded.text
        empty = await _selection(workspace, {**skips, "first": "no data"}, None)
        assert "Empty selection" in empty.text and not empty.side_effects_if_executed
        _ = await _selection(workspace, {}, "sealed")


async def test_unregistered_and_broken_selection(workspace: Path) -> None:
    plans = _seed_selection(workspace)
    _ = (plans / "orphan.md").write_text("---\nstatus: READY\n---\n")
    _ = (plans / "sealed.md").write_text("---\nstatus: READY\nacceptance: 1\n---\n")
    archive = plans / "archive"
    archive.mkdir()
    _ = (archive / "first.md").write_text("---\nstatus: DONE\n---\n")

    result = await _selection(workspace, {"hold": "absent"}, None)
    assert "Ambiguous plan identity" in result.text
    assert "Missing from eligible roadmap" in result.text
    assert "acceptance" in result.text


async def test_newly_blocked_work_stops_before_execution(workspace: Path) -> None:
    from tests.workflows.scenarios import Call, Workflow, run_workflow

    plans = _seed_selection(workspace)
    previous = await _selection(workspace, {}, "hold")
    for name in ("first", "hold", "sealed"):
        _ = (plans / f"{name}.md").write_text(
            "---\nstatus: READY\ndepends_on: [missing]\n---\n"
        )
    current = await _selection(workspace, {}, None)

    assert previous.selected_plan and "Waiting for missing" in current.text
    trace = run_workflow(
        Workflow.DO,
        Call(
            agent_type="implement-code",
            phase="Selection",
            prompt="Run Selection",
            reply={"status": "blocked", "error": current.text},
        ),
    )
    assert trace.phases == ["Selection"]
    assert trace.outcome["reason"] == "blocked"


@pytest.mark.integration
@pytest.mark.timeout(90)
async def test_stdio_previews_leave_handoff_and_experience_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.helpers.runtime_protocol import call_runtime, connect_runtime

    root = tmp_path.resolve() / "example"
    root.mkdir()
    _ = (root / "pyproject.toml").write_text("# Preview fixture\n")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    async with connect_runtime(root, "readonly-preview") as session:
        _ = await call_runtime(
            session, "pipeline_handoff", operation="init", pipeline="implement"
        )
        before = _snapshot(tmp_path)
        for pipeline in ("implement", "commit"):
            response = await call_runtime(
                session, "pipeline_handoff", operation="preview", pipeline=pipeline
            )
            assert response["status"] == "ok"
            assert response["text"] == WorkflowPreview.model_validate(response).text
            assert _snapshot(tmp_path) == before
