"""Public Reference lifecycle checks on non-Git project fixtures."""

import json
from pathlib import Path
from typing import cast
from unittest.mock import patch

import pytest

from cortex.core.artifact_graph import resolve_upstream_plans
from cortex.core.canonical_project import CanonicalProjectIdentity, CanonicalRelation
from cortex.core.plan_identity import is_reversibly_archived
from cortex.validation.roadmap_sync import validate_roadmap_sync
from tests.tools.plan_reversible_archive_support import (
    ORIGINAL_PLAN,
    POLICY_READER,
    archive_fixture_plan,
    archived_path,
    call_plan,
    history_path,
    plans_dir,
    preview_archive,
    roadmap_path,
    run_archive_operation,
)
from tests.tools.plan_reversible_archive_support import (
    archive_fixture as archive_fixture,
)

_REFERENCE_REASON = "Operator retained the completed research for consultation"


def _seed_auxiliary_plan(root: Path, slug: str, dependency: str | None = None) -> None:
    target = plans_dir(root) / f"{slug}.md"
    dependencies = f"\ndepends_on: [{dependency}]" if dependency else ""
    _ = target.write_text(
        f"---\nstatus: PENDING{dependencies}\n---\n", encoding="utf-8"
    )
    roadmap = roadmap_path(root)
    registered = f"- **{slug}** - PENDING - Fixture. Plan: .cortex/plans/{slug}.md\r\n"
    marker = b"\r\n## Historical Operator Decisions"
    content = roadmap.read_bytes()
    assert marker in content
    _ = roadmap.write_bytes(content.replace(marker, registered.encode() + marker))


def _archive_categories(result: dict[str, object]) -> dict[str, str]:
    entries = cast(list[dict[str, str]], result["plans"])
    return {row["slug"]: row["archive_category"] for row in entries if row["archived"]}


@pytest.mark.asyncio
async def test_reference_and_deferred_are_distinct_public_archives(root: Path) -> None:
    _seed_auxiliary_plan(root, "later")
    _ = await archive_fixture_plan(category="Deferred", slug="later")
    _ = await archive_fixture_plan(category="Reference", reason=_REFERENCE_REASON)
    archive_read = await call_plan("get", slug="sample")
    inventory = await call_plan("list", include_archive=True)
    active = await call_plan("list")
    graph = await call_plan("graph")

    assert _archive_categories(inventory) == {
        "sample": "Reference",
        "later": "Deferred",
    }
    assert {row["slug"] for row in cast(list[dict[str, str]], active["plans"])} == {
        "dependent",
        "prerequisite",
    }
    assert active["message"] == "Found 2 plan(s)"
    assert archive_read["archive_reason"] == _REFERENCE_REASON
    assert archive_read["relative_path"] == ".cortex/plans/archive/Reference/sample.md"
    assert "sample" not in cast(list[str], graph["do_candidates"])
    assert cast(dict[str, list[str]], graph["blocked"])["dependent"] == ["sample"]
    assert validate_roadmap_sync(
        root, roadmap_path(root).read_text(encoding="utf-8")
    ).valid


@pytest.mark.asyncio
async def test_canonical_reference_category_requires_no_history_read(
    root: Path,
) -> None:
    _ = await archive_fixture_plan(category="Reference", reason=_REFERENCE_REASON)
    identity = CanonicalProjectIdentity(
        local_root=root,
        canonical_root=root,
        relation=CanonicalRelation.LOCAL_IS_CANONICAL,
        common_git_dir=root / ".git",
        git_revision="a" * 40,
    )
    with (
        patch(
            "cortex.tools.plans.canonical_reads.resolve_canonical_identity",
            return_value=identity,
        ),
        patch(
            "cortex.tools.plans.canonical_reads.local_context_unsafe",
            return_value=False,
        ),
        patch(
            "cortex.tools.plans.canonical_reads.revalidate_revision", return_value=True
        ),
    ):
        result = await call_plan("get", slug="sample", source="canonical")
        inventory = await call_plan("list", source="canonical", include_archive=True)

    assert result["status"] == "success", result
    assert result["archive_category"] == "Reference"
    assert result["archive_reason"] is None
    assert _archive_categories(inventory)["sample"] == "Reference"


@pytest.mark.asyncio
async def test_approval_cannot_authorize_the_other_archive_category(root: Path) -> None:
    deferred = await preview_archive("archive_plan", category="Deferred")
    with patch(POLICY_READER, return_value=json.dumps([deferred]).encode()):
        blocked = await run_archive_operation(
            "archive_plan", deferred, category="Reference"
        )
    assert blocked["status"] == "error"
    assert "No exact administrator" in str(blocked["error"])
    assert (plans_dir(root) / "sample.md").exists()

    _ = await archive_fixture_plan(category="Reference")
    reference = await preview_archive("restore_plan", category="Reference")
    with patch(POLICY_READER, return_value=json.dumps([reference]).encode()):
        blocked = await run_archive_operation(
            "restore_plan", reference, category="Deferred"
        )
    assert blocked["status"] == "error"
    assert "No exact administrator" in str(blocked["error"])
    assert archived_path(root, "Reference").is_file()
    assert not archived_path(root, "Deferred").exists()


def _archived_plan(root: Path, directory: str, slug: str, status: str) -> Path:
    target = archived_path(root, directory, slug)
    target.parent.mkdir(parents=True, exist_ok=True)
    _ = target.write_text(f"---\nstatus: {status}\n---\n", encoding="utf-8")
    return target


@pytest.mark.asyncio
async def test_reference_done_drift_cannot_satisfy_dependency(root: Path) -> None:
    _ = await archive_fixture_plan(category="Reference")
    target = archived_path(root, "Reference")
    _ = target.write_bytes(target.read_bytes().replace(b"'BLOCKED'", b"'DONE'"))
    _ = _archived_plan(root, "Other", "completed-source", "DONE")
    _ = _archived_plan(root, "Cancelled", "cancelled-source", "CANCELLED")
    _seed_auxiliary_plan(root, "done-dependent", "completed-source")
    _seed_auxiliary_plan(root, "cancelled-dependent", "cancelled-source")
    graph = await call_plan("graph")

    assert graph["done"] == ["completed-source"]
    assert graph["cancelled"] == ["cancelled-source"]
    candidates = cast(list[str], graph["do_candidates"])
    assert "sample" not in candidates and "done-dependent" in candidates
    blocked = cast(dict[str, list[str]], graph["blocked"])
    assert blocked["dependent"] == ["sample"]
    assert blocked["cancelled-dependent"] == ["cancelled-source"]
    assert resolve_upstream_plans("dependent", plans_dir(root)) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("operation", ["archive_plan", "restore_plan"])
async def test_reference_refuses_duplicate_identity_across_categories(
    root: Path, operation: str
) -> None:
    if operation == "restore_plan":
        _ = await archive_fixture_plan(category="Reference")
    collision = _archived_plan(root, "Deferred", "sample", "READY")
    before = roadmap_path(root).read_bytes()
    attempted = await call_plan(
        operation,
        slug="sample",
        content=json.dumps(
            {"category": "Reference", "reason": "Fixture", "dry_run": True}
        ),
    )

    assert attempted["status"] == "error"
    assert "Ambiguous plan identity" in str(attempted["error"])
    assert collision.is_file()
    assert archived_path(root, "Reference").exists() == (operation == "restore_plan")
    assert roadmap_path(root).read_bytes() == before


async def _restore_with_hold(root: Path, held: bool) -> dict[str, object]:
    active = plans_dir(root) / "sample.md"
    holds = {str(active): "Verified fixture hold"} if held else {}
    with patch(
        "cortex.tools.plans.reversible_archive_prepare.read_operator_plan_holds",
        return_value=holds,
    ):
        approval = await preview_archive("restore_plan", category="Reference")
        with patch(POLICY_READER, return_value=json.dumps([approval]).encode()):
            restored = await run_archive_operation("restore_plan", approval)
        assert restored["status"] == "success", restored
    with patch(
        "cortex.core.artifact_graph.read_operator_plan_holds", return_value=holds
    ):
        return await call_plan("graph")


@pytest.mark.asyncio
@pytest.mark.parametrize("held", [False, True])
async def test_reference_restores_current_status_without_losing_owner_or_history(
    root: Path, held: bool
) -> None:
    active = plans_dir(root) / "sample.md"
    original = ORIGINAL_PLAN.replace(b"execution: agent", b"execution: operator")
    _ = active.write_bytes(original)
    _ = await archive_fixture_plan(category="Reference", reason=_REFERENCE_REASON)
    prerequisite = plans_dir(root) / "prerequisite.md"
    _ = prerequisite.write_text("---\nstatus: DONE\n---\n", encoding="utf-8")

    graph = await _restore_with_hold(root, held)

    expected = original if held else original.replace(b"'BLOCKED'", b"'READY'")
    assert active.read_bytes() == expected
    assert not archived_path(root, "Reference").exists()
    assert "sample" not in cast(list[str], graph["do_candidates"])
    assert ("sample" in cast(dict[str, str], graph["operator_holds"])) is held
    history = history_path(root).read_text(encoding="utf-8")
    assert _REFERENCE_REASON in history and '"action": "restore"' in history


def test_reversible_identity_guard_ignores_unrelated_archive_reads(root: Path) -> None:
    source = _archived_plan(root, "Reference", "exact", "PENDING")
    ordinary = _archived_plan(root, "Other", "ordinary", "DONE")
    archived_path(root, "Deferred").parent.symlink_to(
        ordinary.parent, target_is_directory=True
    )
    read_text = Path.read_text

    def read_protected(path: Path, *args: object, **kwargs: object) -> str:
        assert path == source
        return read_text(path, encoding="utf-8")

    with patch.object(Path, "read_text", autospec=True, side_effect=read_protected):
        assert is_reversibly_archived(plans_dir(root), "EXACT")
        assert not is_reversibly_archived(plans_dir(root), "ordinary")
