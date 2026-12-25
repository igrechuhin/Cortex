"""Move plans through Cortex and check the documents that point both ways."""

import json
from codecs import BOM_UTF8
from pathlib import Path
from unittest.mock import patch

import pytest

from cortex.core.canonical_project import sha256_bytes
from cortex.core.file_system import FileSystemManager
from cortex.core.models import OperationStatus
from cortex.core.plan_acceptance import acceptance_error, initialize_plan_acceptance
from cortex.tools.plans import completion_transaction
from cortex.tools.plans.completion_archive import archive_completed_plans
from cortex.tools.plans.completion_io import write_owned_reference
from cortex.tools.plans.completion_transaction import run_completion_transaction
from cortex.tools.plans.completion_transaction_io import (
    completion_operations_root,
    hash_text,
    operation_id,
    persist_record,
    record_path,
)
from cortex.tools.plans.completion_transaction_models import CompletionFileKey
from cortex.tools.plans.completion_transaction_prepare import prepare_record
from tests.tools.plan_reversible_archive_support import (
    POLICY_READER,
    archive_fixture_plan,
    archived_path,
    call_plan,
    plans_dir,
    preview_archive,
    run_archive_operation,
)
from tests.tools.plan_reversible_archive_support import (
    archive_fixture as archive_fixture,
)
from tests.tools.test_plan_completion_transaction import (
    assert_original,
    completion_request,
    seed_completion,
)


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_bytes(content.encode())
    return path


def _assert_outgoing_links(archived: Path) -> None:
    body = archived.read_text()
    assert '[next](../../next.md?view=1#part "read me")' in body
    assert "![](../../../wiki/a%20b.png)" in body
    assert "[guide]: <../../../../docs/guide.md#topic>" in body
    assert "[self](sample.md#intro) [section](#intro)" in body
    assert "{{include: ../../../memory-bank/roadmap.md#pending|lines=4}}" in body


@pytest.mark.asyncio
async def test_completion_rebases_links_and_merges_other_transaction_edits(
    tmp_path: Path,
) -> None:
    fixture = seed_completion(tmp_path)
    plans = fixture.plan.parent
    _ = _write(
        fixture.plan,
        fixture.plan_before
        + '[next](./next.md?view=1#part "read me") ![](../wiki/a%20b.png)\n'
        + "[self](sample.md#intro) [section](#intro)\n"
        + "[guide]: <../../docs/guide.md#topic>\n"
        + "{{include: ../memory-bank/roadmap.md#pending|lines=4}}\n",
    )
    archived = plans / "archive/Other/sample.md"
    previous = _write(plans / "archive/Phase2/old.md", "[link](../../sample.md)")
    active = _write(plans / "next.md", "[Sample](./sample.md#intro)\r\n")
    another = "- **Other** - READY - [Sample](../plans/sample.md)\n"
    _ = _write(fixture.roadmap, fixture.roadmap_before + another)
    request = completion_request("[read](../plans/sample.md#intro)")
    request.progress_entry = "[read](../plans/sample.md)"
    result = await run_completion_transaction(fixture.root, request)
    assert result.status == OperationStatus.SUCCESS, result
    assert previous.read_text() == "[link](../Other/sample.md)"
    assert active.read_bytes() == b"[Sample](archive/Other/sample.md#intro)\r\n"
    assert "[Sample](../plans/archive/Other/sample.md)" in fixture.roadmap.read_text()
    for path in (fixture.active, fixture.progress):
        assert "[read](../plans/archive/Other/sample.md" in path.read_text()
    _assert_outgoing_links(archived)
    retry = await run_completion_transaction(fixture.root, request)
    assert retry.idempotent_replay, retry


@pytest.mark.asyncio
async def test_incoming_edits_preserve_code_urls_snapshots_and_exact_identity(
    tmp_path: Path,
) -> None:
    fixture = seed_completion(tmp_path)
    root = fixture.root
    example = (
        "[other](sample.md) [near](.cortex/plans/sample.md.bak)\n"
        "[web](https://example.org/.cortex/plans/sample.md)\n"
        "`[example](.cortex/plans/sample.md)`\n"
        "~~~md\n[fenced](.cortex/plans/sample.md)\n~~~\n"
    )
    readme = _write(root / "README.md", example + "[plan](.cortex/plans/sample.md)")
    wiki = _write(root / ".cortex/wiki/page.md", "[id]: ../plans/%73ample.md#here\n")
    guide = _write(root / "docs/guide.md", "[plan](../.cortex/plans/sample.md)")
    snapshot = _write(
        root / ".cortex/wiki/sources/old.md", "[old](../../plans/sample.md)"
    )
    result = await run_completion_transaction(root, completion_request())
    assert result.status == OperationStatus.SUCCESS, result
    assert (
        readme.read_text() == example + "[plan](.cortex/plans/archive/Other/sample.md)"
    )
    assert wiki.read_text() == "[id]: ../plans/archive/Other/sample.md#here\n"
    assert guide.read_text() == "[plan](../.cortex/plans/archive/Other/sample.md)"
    assert snapshot.read_text() == "[old](../../plans/sample.md)"


@pytest.mark.asyncio
async def test_bulk_archive_follows_mutual_links_across_categories(root: Path) -> None:
    plans = plans_dir(root)
    first = "investigate-20261225.md"
    second = "phase-7-fix.md"
    done = "---\nstatus: COMPLETE\n---\n"
    _ = _write(plans / first, done + f"[second]({second})")
    _ = _write(plans / second, done + f"[first]({first})")
    reference = _write(plans / "watch.md", f"[one]({first}) [two]({second})")
    result = await call_plan("archive_completed")
    assert result["errors"] == []
    assert result["archived"] == [first, second]
    investigation = plans / "archive/Investigations/2026-12-25" / first
    phase = plans / "archive/Phase7" / second
    assert investigation.read_text() == done + f"[second](../../Phase7/{second})"
    assert phase.read_text() == done + f"[first](../Investigations/2026-12-25/{first})"
    assert reference.read_text() == (
        f"[one](archive/Investigations/2026-12-25/{first}) [two](archive/Phase7/{second})"
    )


@pytest.mark.asyncio
async def test_cancellation_updates_incoming_links_only_on_apply(root: Path) -> None:
    plans = plans_dir(root)
    reference = _write(plans / "watch.md", "[plan](sample.md#here)")
    digest = sha256_bytes((plans / "sample.md").read_bytes())
    for preview in (True, False):
        content = json.dumps(
            {"reason": "Retired", "dry_run": preview, "expected_sha256": digest}
        )
        result = await call_plan("archive_cancelled", slug="sample", content=content)
        assert result["status"] == "success", result
        if preview:
            assert result["reference_updates"] == [".cortex/plans/watch.md"]
        expected = "sample.md" if preview else "archive/Cancelled/sample.md"
        assert reference.read_text() == f"[plan]({expected}#here)"


@pytest.mark.asyncio
@pytest.mark.parametrize("category", ["Deferred", "Reference"])
async def test_restore_keeps_links_to_plans_archived_in_the_meantime(
    root: Path, category: str
) -> None:
    plans = plans_dir(root)
    reference = _write(plans / "watch.md", "[plan](sample.md)")
    _ = await archive_fixture_plan(category=category)
    assert reference.read_text() == f"[plan](archive/{category}/sample.md)"
    _ = _write(plans / "prerequisite.md", "---\nstatus: COMPLETE\n---\n")
    assert await archive_completed_plans(root) == (["prerequisite.md"], [])
    assert "../Other/prerequisite.md" in archived_path(root, category).read_text()
    approval = await preview_archive("restore_plan", category=category)
    with patch(POLICY_READER, return_value=json.dumps([approval]).encode()):
        restored = await run_archive_operation("restore_plan", approval)
    assert restored["status"] == "success", restored
    assert reference.read_text() == "[plan](sample.md)"
    assert "archive/Other/prerequisite.md#decision" in (plans / "sample.md").read_text()


@pytest.mark.asyncio
async def test_reference_edits_roll_back_and_recover_after_interruption(
    tmp_path: Path,
) -> None:
    fixture = seed_completion(tmp_path)
    before = BOM_UTF8.decode() + "[plan](sample.md)\r\n"
    reference = _write(fixture.plan.parent / "watch.md", before)
    with patch.object(
        completion_transaction, "_archive", side_effect=OSError("failed")
    ):
        failed = await run_completion_transaction(fixture.root, completion_request())
    assert failed.status == OperationStatus.ERROR and not failed.recovery_required
    assert_original(fixture)
    assert reference.read_bytes() == before.encode()
    with (
        patch.object(completion_transaction, "_archive", side_effect=KeyboardInterrupt),
        pytest.raises(KeyboardInterrupt),
    ):
        _ = await run_completion_transaction(fixture.root, completion_request())
    assert b"archive/Other" in reference.read_bytes()
    result = await run_completion_transaction(fixture.root, completion_request())
    assert result.status == OperationStatus.SUCCESS, result
    assert (
        reference.read_bytes()
        == before.replace("sample.md", "archive/Other/sample.md").encode()
    )


@pytest.mark.asyncio
async def test_recovery_rejects_arbitrary_reference_payload(tmp_path: Path) -> None:
    fixture = seed_completion(tmp_path)
    request = completion_request()
    reference = _write(fixture.plan.parent / "watch.md", "[plan](sample.md)")
    operations = completion_operations_root(fixture.root)
    record = prepare_record(fixture.root, operations, request)
    item = next(
        item for item in record.files if item.key == CompletionFileKey.REFERENCE
    )
    _ = _write(operations / item.before_payload, "unrelated text")
    item.before_hash = hash_text("unrelated text")
    persist_record(record_path(operations, operation_id(request)), record)
    result = await run_completion_transaction(fixture.root, request)
    assert result.recovery_required and "relocation" in str(result.error)
    assert_original(fixture)
    assert reference.read_text() == "[plan](sample.md)"


@pytest.mark.asyncio
async def test_verified_criteria_and_evidence_survive_relocation(
    tmp_path: Path,
) -> None:
    fixture = seed_completion(tmp_path)
    plan = initialize_plan_acceptance(
        "---\ntitle: Sample\nstatus: PENDING\n---\n\n## Success Criteria\n\n"
        + "- [required] sample | See [spec](spec.md) | Inspect | passes"
        + " | pass | passed | [evidence](../../report.md)\n"
    )
    _ = _write(fixture.plan, plan)
    result = await run_completion_transaction(fixture.root, completion_request())
    assert result.status == OperationStatus.SUCCESS, result
    archived = (fixture.plan.parent / "archive/Other/sample.md").read_text()
    assert "[spec](../../spec.md)" in archived
    assert "[evidence](../../../../report.md)" in archived
    assert acceptance_error(archived, complete=True) is None


@pytest.mark.asyncio
async def test_concurrent_reference_edit_preserves_other_documents(
    tmp_path: Path,
) -> None:
    fixture = seed_completion(tmp_path)
    original = "[plan](sample.md)"
    first = _write(fixture.plan.parent / "first.md", original)
    last = _write(fixture.plan.parent / "last.md", original)

    async def edit_before_write(
        manager: FileSystemManager,
        path: Path,
        content: str,
        expected_hash: str,
        expected_exists: bool,
    ) -> None:
        if path == last:
            _ = _write(path, "author edit")
        await write_owned_reference(
            manager, path, content, expected_hash, expected_exists
        )

    with patch.object(
        completion_transaction, "write_owned_reference", edit_before_write
    ):
        result = await run_completion_transaction(fixture.root, completion_request())
    assert result.recovery_required
    assert last.read_text() == "author edit"
    assert first.read_text() == original
    assert_original(fixture)


@pytest.mark.asyncio
async def test_relocation_never_repairs_an_invalid_acceptance_seal(
    tmp_path: Path,
) -> None:
    fixture = seed_completion(tmp_path)
    plan = initialize_plan_acceptance(
        "---\nstatus: PENDING\n---\n\n## Success Criteria\n\n"
        + "- [required] spec | Follow [plan](sample.md) | Inspect | passes\n"
    )
    changed = plan.replace("Inspect", "Different method")
    reference = _write(fixture.plan.parent / "watch.md", changed)
    assert acceptance_error(changed)
    result = await run_completion_transaction(fixture.root, completion_request())
    assert result.status == OperationStatus.SUCCESS, result
    linked = changed.replace("(sample.md)", "(archive/Other/sample.md)")
    assert reference.read_text() == linked
    assert acceptance_error(linked) == acceptance_error(changed)


@pytest.mark.asyncio
async def test_bulk_collision_leaves_unmoved_targets_and_links_alone(
    tmp_path: Path,
) -> None:
    plans = plans_dir(tmp_path)
    before = "---\nstatus: COMPLETE\n---\n[other](next.md)"
    source = _write(plans / "sample.md", before)
    destination = _write(plans / "archive/Other/sample.md", "existing")
    reference = _write(plans / "next.md", "[plan](sample.md)")
    archived, errors = await archive_completed_plans(tmp_path)
    assert archived == [] and "already exists" in str(errors)
    assert source.read_text() == before
    assert destination.read_text() == "existing"
    assert reference.read_text() == "[plan](sample.md)"
