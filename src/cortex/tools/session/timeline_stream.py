"""Read the live handoff JSONL stream without consuming an unfinished record."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import IO

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.phase_outcomes import PhaseStatus
from cortex.experience.timeline_store import Window
from cortex.experience.workflow_history import read_manifest
from cortex.experience.workflow_identity import digest

from .phase_contracts import RESULT_MODELS

READ_LIMIT = 32 * 1024
ANCHOR_SIZE = 128


class Discontinuity(ValueError):
    """A cursor no longer describes the observed byte stream."""


class StreamCursor(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    generation: str = Field(pattern=r"^[a-f0-9]{64}$")
    offset: int = Field(ge=0, le=2**63 - 1)
    size: int = Field(ge=0, le=2**63 - 1)
    anchor: str = Field(pattern=r"^[a-f0-9]{64}$")


class StreamEvent(BaseModel):
    timestamp: AwareDatetime
    phase: str
    status: PhaseStatus


class StreamPage(BaseModel):
    status: str = "ok"
    run_id: str
    events: list[StreamEvent]
    cursor: StreamCursor
    pending_bytes: int


def _live_log(root: Path, window: Window) -> Path:
    if window.ended:
        raise Discontinuity
    directory = (
        get_cortex_path(root, CortexResourceType.SESSION)
        / window.owner
        / window.pipeline
    )
    log = directory / "pipeline.log"
    manifest = directory / "pipeline.json"
    if log.resolve() != log or manifest.is_symlink() or not log.is_file():
        raise Discontinuity
    state = read_manifest(directory)
    if (
        state.get("workflow_run_id") != window.run_id
        or state.get("session_id") != window.owner
        or state.get("pipeline") != window.pipeline
    ):
        raise Discontinuity
    return log


def read_slice(stream: IO[bytes], offset: int, length: int) -> bytes:
    _ = stream.seek(offset)
    return stream.read(length)


def _anchor(stream: IO[bytes], size: int, offset: int) -> str:
    # AI: verify the last observed suffix, including an unfinished line, so
    # truncate-and-regrow at the same inode cannot silently skip new records.
    length = min(ANCHOR_SIZE, size)
    content = read_slice(stream, size - length, length)
    if len(content) != length:
        raise Discontinuity
    return hashlib.sha256(content + str(offset).encode()).hexdigest()


def _records(raw: bytes, limit: int, pipeline: str) -> tuple[list[StreamEvent], int]:
    rows: list[StreamEvent] = []
    offset = 0
    while len(rows) < limit:
        end = raw.find(b"\n", offset)
        if end < 0:
            if not offset and len(raw) == READ_LIMIT:
                raise Discontinuity
            break
        # AI: split bytes before decoding. A UTF-8 character can span writes.
        event = StreamEvent.model_validate_json(raw[offset:end])
        if event.phase not in RESULT_MODELS.get(pipeline, {}):
            event.phase = "custom"
        rows.append(event)
        offset = end + 1
    return rows, offset


def _generation(run_id: str, info: os.stat_result) -> str:
    # cspell:ignore birthtime
    return digest(
        [run_id, info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None)]
    )


def _read_page(
    stream: IO[bytes], window: Window, limit: int, cursor: StreamCursor | None
) -> StreamPage:
    info = os.fstat(stream.fileno())
    size = info.st_size
    key = _generation(window.run_id, info)
    if cursor and (
        cursor.generation != key
        or not cursor.offset <= cursor.size <= size
        or _anchor(stream, cursor.size, cursor.offset) != cursor.anchor
    ):
        raise Discontinuity
    offset = cursor.offset if cursor else 0
    raw = read_slice(stream, offset, min(READ_LIMIT, size - offset))
    events, consumed = _records(raw, limit, window.pipeline)
    offset += consumed
    token = StreamCursor(
        generation=key, offset=offset, size=size, anchor=_anchor(stream, size, offset)
    )
    return StreamPage(
        run_id=window.run_id, events=events, cursor=token, pending_bytes=size - offset
    )


def stream_page(
    root: Path, window: Window, limit: int, cursor: StreamCursor | None
) -> str:
    try:
        path = _live_log(root, window)
        with path.open("rb", buffering=0) as stream:
            page = _read_page(stream, window, limit, cursor)
            if not os.path.samestat(path.stat(), os.fstat(stream.fileno())):
                raise Discontinuity
        return page.model_dump_json()
    except (OSError, ValueError) as exc:
        if cursor or isinstance(exc, Discontinuity):
            raise Discontinuity from exc
        raise
