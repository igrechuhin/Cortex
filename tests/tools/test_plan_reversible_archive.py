"""Public Deferred plan archive/restore lifecycle on synthetic project data."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast
from unittest.mock import patch

import pytest

from cortex.core.artifact_graph import resolve_upstream_plans
from cortex.core.models import PlanStatus
from cortex.tools.plans import completion_transaction
from cortex.tools.plans.completion_transaction_io import (
    completion_operations_root,
    hash_text,
    operation_id,
    read_record,
    record_path,
)
from cortex.tools.plans.completion_transaction_models import (
    CompletionFileKey,
    ReversibleArchiveRequest,
)
from cortex.validation.roadmap_sync import validate_roadmap_sync
from tests.tools.plan_reversible_archive_support import (
    ARCHIVE_REASON,
    ORIGINAL_PLAN,
    ORIGINAL_ROADMAP,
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


@pytest.mark.asyncio
async def test_preview_and_forged_approval_leave_the_plan_active(root: Path) -> None:
    before = {path: path.read_bytes() for path in plans_dir(root).rglob("*.md")}

    approval = await preview_archive("archive_plan")
    with patch(POLICY_READER, side_effect=FileNotFoundError):
        rejected = await run_archive_operation("archive_plan", approval)

    assert rejected["status"] == "error"
    assert "administrator" in str(rejected["error"])
    assert {path: path.read_bytes() for path in plans_dir(root).rglob("*.md")} == before
    assert not history_path(root).exists()
    assert roadmap_path(root).read_bytes() == ORIGINAL_ROADMAP


@pytest.mark.asyncio
async def test_archive_contract_through_public_plan_and_do_graph(root: Path) -> None:
    approval = await archive_fixture_plan()

    active = await call_plan("list")
    archive = await call_plan("list", include_archive=True)
    read = await call_plan("get", slug="sample")
    graph = await call_plan("graph")
    validation = validate_roadmap_sync(
        root, roadmap_path(root).read_text(encoding="utf-8")
    )
    with patch(POLICY_READER, return_value=json.dumps([approval]).encode()):
        replay = await run_archive_operation("archive_plan", approval)

    assert "sample" not in {
        row["slug"] for row in cast(list[dict[str, str]], active["plans"])
    }
    rows = cast(list[dict[str, str]], archive["plans"])
    assert (
        next(row for row in rows if row["slug"] == "sample")["archive_category"]
        == "Deferred"
    )
    assert read["archive_reason"] == ARCHIVE_REASON
    assert "[Prerequisite](../../prerequisite.md#decision)" in str(read["content"])
    assert "sample" not in cast(list[str], graph["do_candidates"])
    assert cast(dict[str, list[str]], graph["blocked"])["dependent"] == ["sample"]
    assert "sample → prerequisite" in str(graph["ascii_dag"])
    assert validation.valid, validation
    assert replay["idempotent_replay"] is True
    assert b"plans/archive/Deferred/sample.md" in roadmap_path(root).read_bytes()
    assert b"Original work." not in roadmap_path(root).read_bytes()


@pytest.mark.asyncio
async def test_restore_recomputes_status_and_round_trips_links(root: Path) -> None:
    _ = await archive_fixture_plan()
    prerequisite = plans_dir(root) / "prerequisite.md"
    _ = prerequisite.write_text("---\nstatus: DONE\n---\n", encoding="utf-8")
    approval = await preview_archive("restore_plan")

    with patch(POLICY_READER, return_value=json.dumps([approval]).encode()):
        result = await run_archive_operation("restore_plan", approval)
        replay = await run_archive_operation("restore_plan", approval)
    graph = await call_plan("graph")

    assert result["status"] == "success", result
    assert replay["idempotent_replay"] is True
    assert not archived_path(root).exists()
    assert (plans_dir(root) / "sample.md").read_bytes() == ORIGINAL_PLAN.replace(
        b"status: 'BLOCKED'", b"status: 'READY'"
    )
    assert "sample" in cast(list[str], graph["do_candidates"])
    assert cast(dict[str, list[str]], graph["blocked"])["dependent"] == ["sample"]
    restored_roadmap = roadmap_path(root).read_bytes()
    assert b"**Sample** - READY - Original work." in restored_roadmap
    assert b"\n" not in restored_roadmap.replace(b"\r\n", b"")
    assert b"[decision](../plans/sample.md#decision)" in roadmap_path(root).read_bytes()
    assert b'"action": "restore"' in history_path(root).read_bytes()


@pytest.mark.asyncio
async def test_archive_is_not_done_even_after_status_drift(root: Path) -> None:
    _ = await archive_fixture_plan()
    archived = archived_path(root)
    _ = archived.write_bytes(archived.read_bytes().replace(b"'BLOCKED'", b"'DONE'"))

    graph = await call_plan("graph")
    repair = await call_plan(
        "repair_status", slug="sample", include_archive=True, status="DONE"
    )
    registered = await call_plan(
        "register",
        plan_title="Sample",
        description="Register archived plan",
        plan_relative_path=".cortex/plans/sample.md",
    )
    created = await call_plan(
        "create", title="Sample", slug="sample", content="# Sample"
    )

    assert "sample" not in cast(list[str], graph["done"])
    assert "sample" not in cast(list[str], graph["do_candidates"])
    assert cast(dict[str, list[str]], graph["blocked"])["dependent"] == ["sample"]
    assert "sample" not in resolve_upstream_plans("dependent", plans_dir(root))
    assert all(row["status"] == "error" for row in (repair, registered, created)), (
        repair,
        registered,
        created,
    )
    assert not (plans_dir(root) / "sample.md").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("which", ["plan", "roadmap", "reason", "project", "action"])
async def test_approval_detects_stale_or_different_inputs(
    root: Path, which: str
) -> None:
    approval = await preview_archive("archive_plan")
    policy = approval.copy()
    if which == "project":
        policy["project_root"] = str(root.parent)
    elif which == "action":
        policy["action"] = "restore"
    elif which in {"plan", "roadmap"}:
        path = plans_dir(root) / "sample.md" if which == "plan" else roadmap_path(root)
        _ = path.write_bytes(path.read_bytes() + b"\r\n")
    overrides = {"reason": "Changed decision"} if which == "reason" else {}

    with patch(POLICY_READER, return_value=json.dumps([policy]).encode()):
        result = await run_archive_operation("archive_plan", approval, **overrides)

    assert result["status"] == "error"
    assert not archived_path(root).exists()
    assert not history_path(root).exists()


@pytest.mark.asyncio
async def test_approved_restore_cannot_use_tampered_history(root: Path) -> None:
    _ = await archive_fixture_plan()
    approval = await preview_archive("restore_plan")
    history = history_path(root)
    tampered = history.read_bytes().replace(
        b"Original work.", b"New false registration."
    )
    _ = history.write_bytes(tampered)

    with patch(POLICY_READER, return_value=json.dumps([approval]).encode()):
        refused = await run_archive_operation("restore_plan", approval)

    assert refused["status"] == "error"
    assert "Stale expected_history_sha256" in str(refused["error"])
    assert archived_path(root).is_file()
    assert not (plans_dir(root) / "sample.md").exists()


@pytest.mark.asyncio
async def test_rollback_and_retry_share_the_completion_journal(root: Path) -> None:
    approval = await preview_archive("archive_plan")
    with patch(POLICY_READER, return_value=json.dumps([approval]).encode()):
        with patch.object(
            completion_transaction, "_archive", side_effect=OSError("fixture failure")
        ):
            failed = await run_archive_operation("archive_plan", approval)
        assert roadmap_path(root).read_bytes() == ORIGINAL_ROADMAP
        assert (plans_dir(root) / "sample.md").read_bytes() == ORIGINAL_PLAN
        assert not history_path(root).exists()
        recovered = await run_archive_operation("archive_plan", approval)

    assert failed["status"] == "error"
    assert failed["recovery_required"] is False
    assert recovered["status"] == "success", recovered
    assert archived_path(root).is_file()


@pytest.mark.asyncio
async def test_restore_rejects_an_existing_active_identity(root: Path) -> None:
    _ = await archive_fixture_plan()
    approval = await preview_archive("restore_plan")
    collision = plans_dir(root) / "sample.md"
    _ = collision.write_text("---\nstatus: READY\n---\n", encoding="utf-8")

    with patch(POLICY_READER, return_value=json.dumps([approval]).encode()):
        refused = await run_archive_operation("restore_plan", approval)

    assert refused["status"] == "error"
    assert archived_path(root).is_file()
    assert collision.is_file()


@pytest.mark.asyncio
async def test_approved_restore_respects_current_hold_and_owner(root: Path) -> None:
    active = plans_dir(root) / "sample.md"
    _ = active.write_bytes(
        ORIGINAL_PLAN.replace(b"execution: agent", b"execution: operator")
    )
    _ = await archive_fixture_plan()
    _ = (plans_dir(root) / "prerequisite.md").write_text(
        "---\nstatus: DONE\n---\n", encoding="utf-8"
    )
    with patch(
        "cortex.tools.plans.reversible_archive_prepare.read_operator_plan_holds",
        return_value={str(active): "Fixture administrator hold"},
    ):
        approval = await preview_archive("restore_plan")
        with patch(POLICY_READER, return_value=json.dumps([approval]).encode()):
            result = await run_archive_operation("restore_plan", approval)

    assert result["status"] == "success", result
    assert b"execution: operator" in active.read_bytes()
    assert PlanStatus.BLOCKED.value.encode() in active.read_bytes()
    assert "sample" not in cast(list[str], (await call_plan("graph"))["do_candidates"])


async def _interrupt_move(
    root: Path, approval: dict[str, object]
) -> tuple[Path, ReversibleArchiveRequest]:
    request = ReversibleArchiveRequest.model_validate(
        {key: value for key, value in approval.items() if key != "project_root"}
    )
    operations = completion_operations_root(root)
    with patch.object(
        completion_transaction, "_archive", side_effect=KeyboardInterrupt
    ):
        with pytest.raises(KeyboardInterrupt):
            _ = await completion_transaction.run_completion_transaction(root, request)
    return operations, request


@pytest.mark.asyncio
async def test_interrupted_archive_recovers_with_the_original_approval(
    root: Path,
) -> None:
    approval = await preview_archive("archive_plan")
    _ = await _interrupt_move(root, approval)
    assert history_path(root).exists()

    with patch(POLICY_READER, return_value=json.dumps([approval]).encode()):
        recovered = await run_archive_operation("archive_plan", approval)

    assert recovered["status"] == "success", recovered
    assert archived_path(root).exists()
    assert history_path(root).read_bytes().count(b'"action": "archive"') == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", ["active", "archived", "history"])
async def test_completed_archive_retry_preserves_diverged_state(
    root: Path, changed: str
) -> None:
    approval = await archive_fixture_plan()
    active = plans_dir(root) / "sample.md"
    archived = archived_path(root)
    history = history_path(root)
    if changed == "active":
        _ = active.write_bytes(ORIGINAL_PLAN)
    elif changed == "archived":
        _ = archived.write_bytes(archived.read_bytes() + b"\r\nExtra note.\r\n")
    else:
        _ = history.write_bytes(
            history.read_bytes().replace(ARCHIVE_REASON.encode(), b"Different reason")
        )
    paths = (active, archived, history, roadmap_path(root))
    before = {path: path.read_bytes() for path in paths if path.exists()}

    with patch(POLICY_READER, return_value=json.dumps([approval]).encode()):
        refused = await run_archive_operation("archive_plan", approval)

    assert refused["status"] == "error", refused
    assert "no longer semantically present" in str(refused["error"])
    assert refused["idempotent_replay"] is False
    assert {path: path.read_bytes() for path in paths if path.exists()} == before


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_journal", [False, True])
async def test_interrupted_archive_cannot_be_superseded_by_a_new_approval(
    root: Path, invalid_journal: bool
) -> None:
    original = await preview_archive("archive_plan")
    replacement = await preview_archive("archive_plan")
    operations, request = await _interrupt_move(root, original)
    record = record_path(operations, operation_id(request))
    if invalid_journal:
        _ = record.write_bytes(b"{invalid journal")
    active = plans_dir(root) / "sample.md"
    paths = (record, history_path(root), roadmap_path(root), active)
    before = {path: path.read_bytes() for path in paths}

    with patch(POLICY_READER, return_value=json.dumps([replacement]).encode()):
        refused = await run_archive_operation("archive_plan", replacement)

    expected = "invalid" if invalid_journal else "needs the original operation"
    assert refused["status"] == "error", refused
    assert expected in str(refused["error"])
    assert {path: path.read_bytes() for path in paths} == before
    assert not archived_path(root).exists()


@pytest.mark.asyncio
async def test_journal_cannot_substitute_a_rollback_preimage(root: Path) -> None:
    approval = await preview_archive("archive_plan")
    operations, request = await _interrupt_move(root, approval)
    record_file = record_path(operations, operation_id(request))
    record = read_record(operations, record_file)
    assert record is not None
    roadmap_item = next(
        row for row in record.files if row.key == CompletionFileKey.ROADMAP
    )
    tampered = "# False rollback payload\n"
    _ = (operations / roadmap_item.before_payload).write_text(
        tampered, encoding="utf-8"
    )
    roadmap_item.before_hash = hash_text(tampered)
    _ = record_file.write_text(record.model_dump_json(), encoding="utf-8")
    before = roadmap_path(root).read_bytes()

    with patch(POLICY_READER, return_value=json.dumps([approval]).encode()):
        refused = await run_archive_operation("archive_plan", approval)

    assert refused["status"] == "error"
    assert refused["recovery_required"] is True
    assert "preimage digest" in str(refused["error"])
    assert roadmap_path(root).read_bytes() == before


@pytest.mark.asyncio
async def test_restore_preserves_status_comment_without_link_rewrites(
    root: Path,
) -> None:
    active = plans_dir(root) / "sample.md"
    original = ORIGINAL_PLAN.replace(
        b"./prerequisite.md#decision", b"https://example.org/prerequisite"
    )
    _ = active.write_bytes(original)
    _ = await archive_fixture_plan()
    assert archived_path(root).read_bytes() == original

    prerequisite = plans_dir(root) / "prerequisite.md"
    _ = prerequisite.write_text("---\nstatus: DONE\n---\n", encoding="utf-8")
    approval = await preview_archive("restore_plan")
    with patch(POLICY_READER, return_value=json.dumps([approval]).encode()):
        result = await run_archive_operation("restore_plan", approval)

    assert result["status"] == "success", result
    assert active.read_bytes() == original.replace(
        b"status: 'BLOCKED'", b"status: 'READY'"
    )
