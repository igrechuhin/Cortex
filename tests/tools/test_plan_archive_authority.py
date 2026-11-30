"""Error and authorization coverage for reversible plan archives."""

# cspell:ignore geteuid

import json
from pathlib import Path
from unittest.mock import patch

import pytest

from cortex.core import operator_plan_holds
from tests.tools.plan_reversible_archive_support import (
    ORIGINAL_PLAN,
    POLICY_READER,
    archive_fixture_plan,
    archived_path,
    call_plan,
    plans_dir,
    preview_archive,
    roadmap_path,
    run_archive_operation,
)
from tests.tools.plan_reversible_archive_support import (
    archive_fixture as archive_fixture,
)


@pytest.mark.parametrize("size", [8, 300_000])
def test_protected_policy_reader_enforces_size(tmp_path: Path, size: int) -> None:
    data = b"x" * size
    path = tmp_path / "policy.json"
    _ = path.write_bytes(data)
    with (
        patch.object(operator_plan_holds.os, "geteuid", return_value=501),
        patch.object(operator_plan_holds.os, "access", return_value=False),
        patch.object(operator_plan_holds, "_administrator_owned", return_value=True),
    ):
        if size > 8:
            with pytest.raises(ValueError, match="too large"):
                _ = operator_plan_holds.read_administrator_policy(path)
        else:
            assert operator_plan_holds.read_administrator_policy(path) == data


def test_protected_policy_reader_refuses_symlink_and_writable_file(
    tmp_path: Path,
) -> None:
    path = tmp_path / "policy.json"
    _ = path.write_text("[]", encoding="utf-8")
    link = tmp_path / "linked.json"
    link.symlink_to(path)

    def writable(candidate: Path, _mode: int) -> bool:
        return candidate == path

    with (
        patch.object(operator_plan_holds.os, "geteuid", return_value=501),
        patch.object(operator_plan_holds, "_administrator_owned", return_value=True),
        patch.object(operator_plan_holds.os, "access", side_effect=writable),
    ):
        with pytest.raises(OSError):
            _ = operator_plan_holds.read_administrator_policy(link)
        with pytest.raises(PermissionError, match="protected"):
            _ = operator_plan_holds.read_administrator_policy(path)


def _draft_request() -> str:
    return json.dumps({"category": "Deferred", "reason": "Decision", "dry_run": True})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "scenario", ["missing-row", "done", "duplicate", "missing-source"]
)
async def test_preview_rejects_ineligible_archive_source(
    root: Path, scenario: str
) -> None:
    active = plans_dir(root) / "sample.md"
    roadmap = roadmap_path(root)
    if scenario == "missing-row":
        lines = roadmap.read_bytes().split(b"\r\n")
        _ = roadmap.write_bytes(
            b"\r\n".join(line for line in lines if b"Original work." not in line)
        )
    elif scenario == "done":
        _ = active.write_bytes(ORIGINAL_PLAN.replace(b"'BLOCKED'", b"'DONE'"))
    elif scenario == "duplicate":
        copy = plans_dir(root) / "archive/Other/sample.md"
        copy.parent.mkdir(parents=True)
        _ = copy.write_bytes(ORIGINAL_PLAN)
    else:
        active.unlink()

    result = await call_plan(
        "archive_plan",
        slug="sample",
        content=_draft_request(),
    )

    assert result["status"] == "error"
    assert not archived_path(root).exists()


@pytest.mark.asyncio
async def test_unmanaged_archived_file_is_readable_but_cannot_be_restored(
    root: Path,
) -> None:
    archive = archived_path(root)
    archive.parent.mkdir(parents=True)
    _ = (plans_dir(root) / "sample.md").rename(archive)

    read = await call_plan("get", slug="sample")
    result = await call_plan(
        "restore_plan",
        slug="sample",
        content=_draft_request(),
    )

    assert read["status"] == "success" and read["archive_reason"] is None
    assert result["status"] == "error"
    assert "original archive history" in str(result["error"])


@pytest.mark.asyncio
async def test_approved_edited_archive_can_be_restored_and_rebased(root: Path) -> None:
    _ = await archive_fixture_plan()
    archive = archived_path(root)
    _ = archive.write_bytes(archive.read_bytes() + b"\r\nNew archived context.\r\n")
    approval = await preview_archive("restore_plan")

    with patch(POLICY_READER, return_value=json.dumps([approval]).encode()):
        result = await run_archive_operation("restore_plan", approval)

    assert result["status"] == "success", result
    active = (plans_dir(root) / "sample.md").read_bytes()
    assert b"New archived context." in active
    assert b"[Prerequisite](prerequisite.md#decision)" in active
