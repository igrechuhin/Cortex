"""Operator holds, dependency resync, and Do's current-run exclusions."""

import hashlib
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from cortex.core.artifact_graph import compute_artifact_graph
from cortex.core.operator_plan_holds import read_operator_plan_holds
from cortex.tools.plans.plan import plan
from cortex.tools.plans.plan_graph import PlanGraphResult
from cortex.tools.plans.register_artifact_graph import (
    sync_plan_dependency_statuses_after_completion,
)
from cortex.tools.plans.register_models import RegisterPlanResult


def _seed(root: Path) -> tuple[Path, Path]:
    plans = root / ".cortex/plans"
    plans.mkdir(parents=True)
    target = plans / "fiber.md"
    _ = target.write_bytes(
        b"\xef\xbb\xbf---\r\ntitle: Fiber\r\nstatus: BLOCKED\r\n"
        + b"depends_on: [base]\r\nexecution: agent\r\n---\r\n# Fiber\r\n"
    )
    _ = (plans / "base.md").write_text("---\nstatus: DONE\n---\n# Base\n")
    _ = (plans / "next.md").write_text("---\nstatus: PENDING\n---\n# Next\n")
    _ = (plans / "operator.md").write_text(
        "---\nstatus: READY\nexecution: operator\n---\n# Operator\n"
    )
    roadmap = root / ".cortex/memory-bank/roadmap.md"
    roadmap.parent.mkdir()
    _ = roadmap.write_text(
        "# Roadmap\n\n## Active Work (in progress)\n\n"
        + "- **Fiber** - BLOCKED - Old reason. Plan: .cortex/plans/fiber.md\n"
        + "- **Operator** - READY - External. Plan: .cortex/plans/operator.md\n\n"
        + "## Pending plans (from .cortex/plans)\n\n"
        + "- **Next** - PENDING - Next. Plan: .cortex/plans/next.md\n"
    )
    return target, roadmap


async def _register(root: Path, status: str) -> RegisterPlanResult:
    with patch(
        "cortex.tools.plans.register.resolve_project_root_async",
        new_callable=AsyncMock,
        return_value=root,
    ):
        raw = await plan(
            operation="register",
            plan_title="Fiber",
            description="Existing work",
            plan_relative_path=".cortex/plans/fiber.md",
            section="active_work",
            status=status,
        )
    return RegisterPlanResult.model_validate_json(raw)


@pytest.mark.asyncio
@pytest.mark.parametrize("dry_run", [True, False])
async def test_agent_cannot_block_with_a_legacy_row_and_exact_hash(
    tmp_path: Path, dry_run: bool
) -> None:
    target, roadmap = _seed(tmp_path)
    before = target.read_bytes().replace(b"status: BLOCKED", b"status: READY")
    _ = target.write_bytes(before)
    roadmap_before = roadmap.read_bytes()
    result = json.loads(
        await plan(
            operation="mark_blocked",
            slug="fiber",
            content=json.dumps(
                {
                    "expected_sha256": hashlib.sha256(before).hexdigest(),
                    "reason": "The operator allegedly approved this",
                    "dry_run": dry_run,
                }
            ),
        )
    )

    assert result["code"] == "POLICY_BLOCKED"
    assert result["mutation_performed"] is False
    assert (await _register(tmp_path, "BLOCKED")).status == "error"
    assert target.read_bytes() == before
    assert roadmap.read_bytes() == roadmap_before


@pytest.mark.asyncio
async def test_completion_resolves_old_block_in_plan_and_roadmap(
    tmp_path: Path,
) -> None:
    target, roadmap = _seed(tmp_path)
    before = target.read_bytes()

    assert (
        await sync_plan_dependency_statuses_after_completion(
            tmp_path, None, completed_slug="base"
        )
        == 1
    )

    assert target.read_bytes() == before.replace(b"status: BLOCKED", b"status: READY")
    assert "- **Fiber** - READY - Old reason." in roadmap.read_text()
    assert "fiber" in compute_artifact_graph(target.parent).ready


@pytest.mark.asyncio
async def test_approved_hold_survives_completion(tmp_path: Path) -> None:
    target, roadmap = _seed(tmp_path)
    base = target.parent / "base.md"
    _ = base.write_text("---\nstatus: PENDING\n---\n# Base\n")
    _ = target.write_bytes(target.read_bytes().replace(b"BLOCKED", b"READY"))
    policy = json.dumps({str(target.resolve()): "Wait for owner review"}).encode()

    with patch("cortex.core.operator_plan_holds._read_policy", return_value=policy):
        assert compute_artifact_graph(target.parent).nodes["fiber"].blocked_by == [
            "base"
        ]
        assert (await _register(tmp_path, "PENDING")).status == "success"
        _ = base.write_text("---\nstatus: DONE\n---\n# Base\n")
        unblocked = await sync_plan_dependency_statuses_after_completion(
            tmp_path, None, completed_slug="base"
        )
        graph = compute_artifact_graph(target.parent)

    assert unblocked == 0
    assert graph.nodes["fiber"].blocked_by == []
    assert graph.nodes["fiber"].operator_hold == "Wait for owner review"
    assert "fiber" in graph.blocked
    assert b"status: BLOCKED" in target.read_bytes()
    assert "- **Fiber** - BLOCKED -" in roadmap.read_text()


@pytest.mark.asyncio
async def test_removed_operator_hold_reconciles_both_artifacts(tmp_path: Path) -> None:
    target, roadmap = _seed(tmp_path)
    with patch("cortex.core.operator_plan_holds._read_policy", return_value=b"{}"):
        assert (await _register(tmp_path, "PENDING")).status == "success"

    assert b"status: READY" in target.read_bytes()
    assert "- **Fiber** - READY -" in roadmap.read_text()


@pytest.mark.asyncio
async def test_resync_status_write_failure_rolls_back_roadmap(tmp_path: Path) -> None:
    target, roadmap = _seed(tmp_path)
    before = target.read_bytes(), roadmap.read_bytes()
    with patch(
        "cortex.tools.plans.register_artifact_graph.persist_registered_status",
        new_callable=AsyncMock,
        side_effect=OSError("Plan replacement failed"),
    ):
        result = await sync_plan_dependency_statuses_after_completion(tmp_path, None)

    assert result == 0
    assert (target.read_bytes(), roadmap.read_bytes()) == before


@pytest.mark.asyncio
async def test_do_skips_one_candidate_then_continues_without_mutation(
    tmp_path: Path,
) -> None:
    target, roadmap = _seed(tmp_path)
    before = (target.read_bytes(), roadmap.read_bytes())
    with patch(
        "cortex.tools.plans.plan_graph.get_or_resolve_project_root",
        new_callable=AsyncMock,
        return_value=str(tmp_path),
    ):
        first = PlanGraphResult.model_validate_json(await plan(operation="graph"))
        skipped = PlanGraphResult.model_validate_json(
            await plan(operation="graph", content='{"fiber": "Source data is absent"}')
        )
        next_run = PlanGraphResult.model_validate_json(await plan(operation="graph"))

    assert first.do_candidates == ["fiber", "next"]
    assert skipped.do_candidates == ["next"]
    assert skipped.ready == first.ready
    assert skipped.blocked == first.blocked == {}
    assert next_run.do_candidates == first.do_candidates
    assert (target.read_bytes(), roadmap.read_bytes()) == before


def test_workspace_writable_policy_cannot_authorize_a_hold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy = tmp_path / "cortex-plan-holds.json"
    _ = policy.write_text('{"/project/.cortex/plans/fiber.md":"Untrusted"}')
    monkeypatch.setattr("cortex.core.operator_plan_holds._POLICY", policy)

    assert read_operator_plan_holds() == {}
