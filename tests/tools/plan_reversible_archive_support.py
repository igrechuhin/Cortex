"""Shared synthetic project data for reversible archive regressions."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import TypedDict, Unpack, cast
from unittest.mock import AsyncMock, patch

import pytest

from cortex.core.usage_context import get_current_project_root, set_current_project_root
from cortex.tools.plans.plan import plan

ORIGINAL_PLAN = (
    b"\xef\xbb\xbf---\r\ntitle: Sample\r\nstatus: 'BLOCKED' # original status\r\n"
    b"depends_on: [prerequisite]\r\nexecution: agent\r\n---\r\n\r\n"
    b"# Sample\r\n\r\n[Prerequisite](./prerequisite.md#decision)\r\n\r\n"
    b"## Change History\r\n\r\n- Preserved original decision.\r\n"
)
ORIGINAL_ROADMAP = (
    b"# Roadmap\r\n\r\n## Pending plans (from .cortex/plans)\r\n\r\n"
    b"- **Sample** - BLOCKED - Original work. Plan: .cortex/plans/sample.md\r\n"
    b"- **Dependent** - PENDING - Plan: .cortex/plans/dependent.md\r\n"
    b"- **Prerequisite** - READY - Plan: .cortex/plans/prerequisite.md\r\n"
    b"\r\n## Historical Operator Decisions\r\n\r\n"
    b"- Old note for `plans/sample.md`.\r\n"
    b"- See [decision](../plans/sample.md#decision).\r\n"
)
ARCHIVE_REASON = "Operator postponed the remaining work"
POLICY_READER = "cortex.tools.plans.reversible_archive_policy.read_administrator_policy"


def seed_archive_project(root: Path) -> None:
    """Write the minimum project documents for a Deferred round trip."""
    plans = root / ".cortex/plans"
    plans.mkdir(parents=True)
    roadmap = root / ".cortex/memory-bank/roadmap.md"
    roadmap.parent.mkdir()
    _ = (plans / "sample.md").write_bytes(ORIGINAL_PLAN)
    _ = (plans / "prerequisite.md").write_text(
        "---\nstatus: READY\n---\n", encoding="utf-8"
    )
    _ = (plans / "dependent.md").write_text(
        "---\nstatus: PENDING\ndepends_on: [sample]\n---\n", encoding="utf-8"
    )
    _ = roadmap.write_bytes(ORIGINAL_ROADMAP)


@pytest.fixture(name="root")
def archive_fixture(tmp_path: Path) -> Iterator[Path]:
    """Bind Plan calls to a non-Git local fixture with no live plans."""
    root = tmp_path.resolve()
    seed_archive_project(root)
    previous = get_current_project_root()
    set_current_project_root(root)
    with (
        patch(
            "cortex.core.project_root_resolver.resolve_project_root_async",
            new=AsyncMock(return_value=root),
        ),
        patch(
            "cortex.tools.plans.crud.resolve_project_root_async",
            new=AsyncMock(return_value=root),
        ),
        patch(
            "cortex.tools.plans.register.resolve_project_root_async",
            new=AsyncMock(return_value=root),
        ),
        patch(
            "cortex.tools.plans.operations_log_hooks.resolve_project_root_async",
            new=AsyncMock(return_value=root),
        ),
        patch("cortex.core.mcp_stability_usage.get_current_managers", return_value={}),
    ):
        try:
            yield root
        finally:
            set_current_project_root(previous)


def plans_dir(root: Path) -> Path:
    return root / ".cortex/plans"


def roadmap_path(root: Path) -> Path:
    return root / ".cortex/memory-bank/roadmap.md"


def archived_path(root: Path, category: str = "Deferred", slug: str = "sample") -> Path:
    return plans_dir(root) / "archive" / category / f"{slug}.md"


def history_path(root: Path) -> Path:
    return plans_dir(root) / "archive/.lifecycle/sample.md.json"


class _PlanArguments(TypedDict, total=False):
    slug: str
    content: str
    include_archive: bool
    status: str
    title: str
    plan_title: str
    description: str
    plan_relative_path: str
    source: str


async def call_plan(
    operation: str, **data: Unpack[_PlanArguments]
) -> dict[str, object]:
    return cast(dict[str, object], json.loads(await plan(operation=operation, **data)))


async def preview_archive(
    operation: str,
    *,
    category: str = "Deferred",
    slug: str = "sample",
    reason: str = ARCHIVE_REASON,
) -> dict[str, object]:
    result = await call_plan(
        operation,
        slug=slug,
        content=json.dumps({"category": category, "dry_run": True, "reason": reason}),
    )
    assert result["status"] == "success", result
    return cast(dict[str, object], result["approval"])


async def run_archive_operation(
    operation: str,
    approval: dict[str, object],
    *,
    slug: str = "sample",
    **overrides: object,
) -> dict[str, object]:
    allowed = {
        "reason",
        "category",
        "approval_id",
        "expected_sha256",
        "expected_roadmap_sha256",
        "expected_history_sha256",
    }
    payload = {key: value for key, value in approval.items() if key in allowed}
    payload.update({"dry_run": False, **overrides})
    return await call_plan(operation, slug=slug, content=json.dumps(payload))


async def archive_fixture_plan(
    *, category: str = "Deferred", slug: str = "sample", reason: str = ARCHIVE_REASON
) -> dict[str, object]:
    approval = await preview_archive(
        "archive_plan", category=category, slug=slug, reason=reason
    )
    with patch(POLICY_READER, return_value=json.dumps([approval]).encode()):
        result = await run_archive_operation("archive_plan", approval, slug=slug)
    assert result["status"] == "success", result
    return approval
