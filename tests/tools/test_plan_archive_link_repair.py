"""Public Plan operation for locating and repairing historical archive links."""

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from cortex.core.file_system import FileSystemManager
from cortex.core.plan_acceptance import acceptance_error, initialize_plan_acceptance
from cortex.tools.plans.completion_io import write_owned_reference
from tests.tools.plan_reversible_archive_support import (
    archive_fixture as archive_fixture,
)
from tests.tools.plan_reversible_archive_support import (
    archived_path,
    call_plan,
    plans_dir,
    roadmap_path,
)

_OPERATION = "repair_archive_links"
_APPLY = '{"dry_run":false}'


def _document(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_bytes(text.encode())
    return path


def _archived(root: Path, name: str = "old", category: str = "Other") -> Path:
    return _document(
        archived_path(root, category, name), "---\nstatus: DONE\n---\n# Original\n"
    )


@pytest.mark.asyncio
async def test_preview_apply_and_repeat_preserve_non_destination_bytes(
    root: Path,
) -> None:
    target = _archived(root)
    active = plans_dir(root) / "sample.md"
    before = active.read_bytes() + (
        b'[read](./old.md?view=1#intro "title")\r\n'
        + b'[alias]: <old.md#intro> "detail"\r\n'
        + b"{{include: old.md#part|lines=3}}\r\n"
    )
    _ = active.write_bytes(before)
    files = {path: path.read_bytes() for path in root.rglob("*.md")}
    preview = await call_plan(_OPERATION)
    assert preview["status"] == "success" and preview["dry_run"] is True
    assert preview["repairable_links"] == 3 and preview["repaired_links"] == 0
    assert preview["affected_files"] == 1
    assert {path: path.read_bytes() for path in root.rglob("*.md")} == files
    options = {"dry_run": False, "expected_preview_digest": preview["preview_digest"]}
    result = await call_plan(_OPERATION, content=json.dumps(options))
    assert result["status"] == "success" and result["repaired_links"] == 3
    expected = before.replace(b"./old.md", b"old.md")
    assert active.read_bytes() == expected.replace(b"old.md", b"archive/Other/old.md")
    assert target.read_bytes() == files[target]
    assert roadmap_path(root).read_bytes() == files[roadmap_path(root)]
    repeat = await call_plan(_OPERATION, content=_APPLY)
    assert repeat["repaired_links"] == 0 and repeat["affected_files"] == 0


@pytest.mark.asyncio
async def test_repair_uses_each_document_directory_and_actual_target(
    root: Path,
) -> None:
    _ = _archived(root, "old", "Investigations/2026-12-15")
    old = "archive/Investigations/2026-12-15/old.md"
    path = _document(root / "docs/guide.md", "[one](../.cortex/plans/old.md)")
    wiki = _document(root / ".cortex/wiki/note.md", "[two](../plans/%6Fld.md)")
    memory = _document(
        root / ".cortex/memory-bank/progress.md", "[three](../plans/old.md)"
    )
    archived = _document(
        plans_dir(root) / "archive/Other/earlier.md",
        "[four](old.md) [five](../../old.md) [six](archive/Other/old.md)",
    )
    root_doc = _document(
        root / "README.md", "[seven](.cortex/plans/archive/Cancelled/old.md)"
    )
    result = await call_plan(_OPERATION, content=_APPLY)
    assert result["status"] == "success", result
    assert result["affected_files"] == 5 and result["repaired_links"] == 7
    assert path.read_text() == f"[one](../.cortex/plans/{old})"
    assert wiki.read_text() == f"[two](../plans/{old})"
    assert memory.read_text() == f"[three](../plans/{old})"
    assert archived.read_text().count("(../Investigations/2026-12-15/old.md)") == 3
    assert root_doc.read_text() == f"[seven](.cortex/plans/{old})"


@pytest.mark.asyncio
async def test_repair_does_not_guess_from_basename_or_edit_examples(root: Path) -> None:
    _ = _archived(root)
    _ = _document(root / "docs/old.md", "existing ordinary document")
    examples = (
        "[unrelated](missing/old.md) [working](old.md) [anchor](#old.md)\n"
        "[url](https://example.org/.cortex/plans/old.md)\n"
        "[working archive](../.cortex/plans/archive/Other/old.md)\n"
        "`[example](../.cortex/plans/old.md)`\n"
        "~~~markdown\n[code](../.cortex/plans/old.md)\n~~~\n"
        "    [example](../.cortex/plans/old.md)\n"
    )
    guide = _document(root / "docs/info.md", examples)
    snapshot = _document(
        root / ".cortex/wiki/sources/note.md", "[old](../../plans/old.md)"
    )
    history = _document(root / ".cortex/history/note.md", "[old](../plans/old.md)")
    record = _document(
        plans_dir(root) / "archive/Phase3/later.md", "[docs](../docs/old.md)"
    )
    before = {p: p.read_bytes() for p in (guide, snapshot, history, record)}
    result = await call_plan(_OPERATION, content=_APPLY)
    assert result["status"] == "success", result
    assert result["affected_files"] == 0 and result["unresolved_links"] == 0
    assert {p: p.read_bytes() for p in before} == before


@pytest.mark.asyncio
async def test_duplicate_missing_active_and_scaffold_are_not_archive_matches(
    root: Path,
) -> None:
    _ = _archived(root, "clash", "Deferred")
    _ = _archived(root, "clash", "Reference")
    _ = _archived(root, "README")
    _ = _archived(root, "safe", "Cancelled")
    source = "[dup](clash.md) [missing](lost.md) [live](sample.md) [index](README.md) [ok](safe.md)"
    ref = _document(plans_dir(root) / "watch.md", source)
    result = await call_plan(_OPERATION, content=_APPLY)
    assert result["repaired_links"] == 1 and result["unresolved_links"] == 2
    assert "ambiguous" in str(result["unresolved"])
    assert "no_archived_plan" in str(result["unresolved"])
    assert ref.read_text() == source.replace("(safe.md)", "(archive/Cancelled/safe.md)")


@pytest.mark.asyncio
async def test_scoped_repair_and_stale_preview_refusal(root: Path) -> None:
    _ = _archived(root, "first")
    _ = _archived(root, "second")
    ref = _document(plans_dir(root) / "watch.md", "[one](first.md) [two](second.md)")
    preview = await call_plan(_OPERATION, slug="first")
    assert preview["repairable_links"] == 1
    edited = ref.read_text() + "\nAuthor edit\n"
    _ = _document(ref, edited)
    options = {"dry_run": False, "expected_preview_digest": preview["preview_digest"]}
    stale = await call_plan(_OPERATION, slug="first", content=json.dumps(options))
    assert stale["status"] == "error" and "Stale" in str(stale["error"])
    assert ref.read_text() == edited
    result = await call_plan(_OPERATION, slug="first", content=_APPLY)
    assert result["repaired_links"] == 1
    assert ref.read_text() == edited.replace("(first.md)", "(archive/Other/first.md)")


@pytest.mark.asyncio
async def test_repair_preserves_verified_plan_acceptance(root: Path) -> None:
    _ = _archived(root)
    plan = initialize_plan_acceptance(
        "---\nstatus: PENDING\n---\n\n## Success Criteria\n\n"
        + "- [required] spec | Read [spec](old.md) | Inspect | passes"
        + " | pass | passed | [evidence](old.md#here)\n"
    )
    ref = _document(plans_dir(root) / "review.md", plan)
    result = await call_plan(_OPERATION, content=_APPLY)
    assert result["repaired_links"] == 2
    assert acceptance_error(ref.read_text(), complete=True) is None
    assert "status: PENDING" in ref.read_text()


@pytest.mark.asyncio
async def test_failure_preserves_concurrent_edit_and_restores_prior_repair(
    root: Path,
) -> None:
    _ = _archived(root)
    a = _document(plans_dir(root) / "a.md", "[one](old.md)")
    b = _document(plans_dir(root) / "b.md", "[two](old.md)")

    async def inject(
        manager: FileSystemManager, path: Path, content: str, digest: str, exists: bool
    ) -> None:
        if path == b:
            _ = _document(b, "Concurrent edit")
        await write_owned_reference(manager, path, content, digest, exists)

    with patch("cortex.tools.plans.archive_link_repair.write_owned_reference", inject):
        result = await call_plan(_OPERATION, content=_APPLY)
    assert result["status"] == "error"
    assert a.read_text() == "[one](old.md)" and b.read_text() == "Concurrent edit"


@pytest.mark.asyncio
@pytest.mark.parametrize("options", ['{"dry_run": "false"}', '{"apply": true}', "{"])
async def test_repair_rejects_wrong_options(root: Path, options: str) -> None:
    _ = _archived(root)
    ref = _document(plans_dir(root) / "watch.md", "[link](old.md)")
    assert (await call_plan(_OPERATION, content=options))["status"] == "error"
    assert (await call_plan(_OPERATION, content=_APPLY, slug="../old"))[
        "status"
    ] == "error"
    assert (await call_plan(_OPERATION, content=_APPLY, source="canonical"))[
        "status"
    ] == "error"
    assert ref.read_text() == "[link](old.md)"


@pytest.mark.asyncio
async def test_repair_rejects_symlink_without_external_edits(root: Path) -> None:
    _ = _archived(root)
    outside = _document(root / "external.txt", "[link](old.md)")
    (plans_dir(root) / "watch.md").symlink_to(outside)
    result = await call_plan(_OPERATION, content=_APPLY)
    assert result["status"] == "error" and "symlink" in str(result["error"])
    assert outside.read_text() == "[link](old.md)"


@pytest.mark.asyncio
async def test_new_duplicate_during_apply_rolls_back_links(root: Path) -> None:
    _ = _archived(root)
    ref = _document(plans_dir(root) / "watch.md", "[link](old.md)")

    async def add_duplicate(
        manager: FileSystemManager, path: Path, content: str, digest: str, exists: bool
    ) -> None:
        await write_owned_reference(manager, path, content, digest, exists)
        _ = _archived(root, category="Reference")

    with patch(
        "cortex.tools.plans.archive_link_repair.write_owned_reference", add_duplicate
    ):
        result = await call_plan(_OPERATION, content=_APPLY)
    assert result["status"] == "error"
    assert ref.read_text() == "[link](old.md)"


@pytest.mark.asyncio
async def test_previous_archive_category_and_cortex_relative_plan_link(
    root: Path,
) -> None:
    _ = _archived(root, category="Cancelled")
    peer = _document(
        plans_dir(root) / "archive/Phase3/peer.md",
        "[plan](../Deferred/old.md) [guide](../docs/old.md)",
    )
    note = _document(root / ".cortex/memory-bank/help.md", "[plan](plans/old.md)")
    result = await call_plan(_OPERATION, content=_APPLY)
    assert result["repaired_links"] == 2
    assert peer.read_text() == "[plan](../Cancelled/old.md) [guide](../docs/old.md)"
    assert note.read_text() == "[plan](../plans/archive/Cancelled/old.md)"
