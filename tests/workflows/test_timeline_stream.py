"""Incremental public timeline reads consume only complete records."""

import json
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch

import pytest

from cortex.core.usage_context import get_current_project_root, set_current_project_root
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from cortex.tools.session.pipeline_handoff_io import op_clear, op_init, op_mark_running
from cortex.tools.session.timeline_stream import (
    ANCHOR_SIZE,
    READ_LIMIT,
    StreamPage,
    read_slice,
)


@pytest.fixture()
def log(tmp_path: Path) -> Iterator[Path]:
    previous = get_current_project_root()
    set_current_project_root(tmp_path)
    try:
        start = json.loads(op_init(tmp_path, "implement", None))
        _ = op_mark_running(tmp_path, "implement", "code")
        yield Path(start["pipeline_dir"]) / "pipeline.log"
    finally:
        set_current_project_root(previous)


async def _poll(cursor: object = None) -> str:
    data = {"view": "stream", "cursor": cursor, "limit": 5}
    return await pipeline_handoff("timeline", "implement", data=data)


async def _page(previous: StreamPage | None = None) -> StreamPage:
    raw = await _poll(previous.cursor.model_dump() if previous else None)
    assert "private" not in raw
    return StreamPage.model_validate_json(raw)


async def test_partial_bytes_and_repeated_polls(log: Path) -> None:
    row = '{"phase":"private","status":"failed","timestamp":"2026-12-25T09:00:00Z","note":"€"}\n'.encode()
    first = await _page()
    assert len(first.events) == 1 and first.pending_bytes == 0
    with log.open("ab", buffering=0) as file:
        _ = file.write(row[:-5])
        partial = await _page(first)
        assert not partial.events and partial.pending_bytes == len(row) - 5
        _ = file.write(row[-5:-1])
        waiting = await _page(partial)
        assert not waiting.events and waiting.pending_bytes == len(row) - 1
        _ = file.write(row[-1:])
        complete = await _page(waiting)
        assert [event.phase for event in complete.events] == ["custom"]
        assert not (await _page(complete)).events


async def test_bounded_suffix_after_large_prefix(log: Path) -> None:
    row = log.read_bytes()
    _ = log.write_bytes(row * 35)
    page = await _page()
    for _ in range(6):
        page = await _page(page)
    assert not page.pending_bytes
    with log.open("ab") as file:
        _ = file.write(row * 1000)
    with patch(
        "cortex.tools.session.timeline_stream.read_slice", wraps=read_slice
    ) as read:
        next_page = await _page(page)
    sizes = [call.args[2] for call in read.call_args_list]
    assert read.call_args_list[1].args[1] == page.cursor.offset
    assert len(next_page.events) == 5 and next_page.pending_bytes > 0
    assert sizes == [ANCHOR_SIZE, READ_LIMIT, ANCHOR_SIZE]


@pytest.mark.parametrize(
    "change", ["rotate", "truncate", "rewrite", "foreign", "deleted"]
)
async def test_changed_generation_requires_resync(log: Path, change: str) -> None:
    page = await _page()
    if change == "rotate":
        other = log.with_suffix(".old")
        _ = log.rename(other)
        _ = log.write_bytes(other.read_bytes())
    elif change == "truncate":
        _ = log.write_bytes(b"")
    elif change == "rewrite":
        _ = log.write_bytes(b"?" * log.stat().st_size)
    elif change == "foreign":
        root = get_current_project_root()
        assert root is not None
        _ = op_clear(root, "implement")
        _ = op_init(root, "implement", None)
        _ = op_mark_running(root, "implement", "code")
    else:
        log.unlink()
    result = json.loads(await _poll(page.cursor.model_dump()))
    assert result["status"] == "discontinuity" and "events" not in result


async def test_overlong_line_and_stale_manifest(log: Path) -> None:
    _ = log.write_bytes(b"x" * READ_LIMIT)
    assert json.loads(await _poll())["status"] == "discontinuity"
    _ = (log.parent / "pipeline.json").write_text("{}")
    assert json.loads(await _poll())["status"] == "discontinuity"


async def test_cursor_view_mismatch_and_closed_stream(log: Path) -> None:
    page = await _page()
    wrong = await pipeline_handoff(
        "timeline", "implement", data={"cursor": page.cursor.model_dump()}
    )
    assert json.loads(wrong)["status"] == "discontinuity"
    root = get_current_project_root()
    assert root is not None
    _ = op_clear(root, "implement")
    closed = await pipeline_handoff(
        "timeline",
        "implement",
        data={
            "view": "stream",
            "run_id": page.run_id,
            "cursor": page.cursor.model_dump(),
        },
    )
    assert json.loads(closed)["status"] == "discontinuity"


async def test_live_reads_reject_links_and_incomplete_metadata(log: Path) -> None:
    previous = log.with_suffix(".previous")
    _ = log.rename(previous)
    log.symlink_to(previous)
    assert json.loads(await _poll())["status"] == "discontinuity"
    log.unlink()
    _ = previous.rename(log)
    _ = log.write_bytes(b"{}\n")
    assert json.loads(await _poll())["status"] == "unavailable"
