"""Exercise local SQLite state through the production Cortex stdio protocol."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import cast

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import ListRootsResult, Root, TextContent
from pydantic import FileUrl

from cortex.core.runtime_state import (
    RuntimeDatabase,
    experience_db_path,
    legacy_database_path,
    temporal_db_path,
)
from cortex.experience.recorder import record_phase_event
from cortex.memory.temporal_store import (
    TemporalFact,
    TemporalFactCategory,
    TemporalMemoryStore,
)

_SESSION_ID = "runtime-protocol-session"
_LEGACY_SUBJECT = "legacy-milestone"


def _git(root: Path, *arguments: str) -> bytes:
    return subprocess.check_output(["git", *arguments], cwd=root, timeout=15)


def _commit_fixture(root: Path, message: str) -> None:
    _ = _git(
        root,
        "-c",
        "user.name=Runtime Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-qm",
        message,
    )


@asynccontextmanager
async def _connect(root: Path) -> AsyncIterator[ClientSession]:
    source = Path(__file__).resolve().parents[2] / "src"
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "cortex.main"],
        cwd=root,
        env={
            **os.environ,
            "PYTHONPATH": str(source),
            "CORTEX_PIPELINE_SESSION_ID": _SESSION_ID,
            "CORTEX_SKIP_SYNAPSE_UPDATE": "1",
            "CORTEX_USE_FALLBACK_ROOT": "0",
            "CORTEX_EXPERIENCE_RECORDING": "1",
        },
    )

    async def roots(context: object) -> ListRootsResult:
        return ListRootsResult(
            roots=[Root(uri=FileUrl(root.as_uri()), name="runtime-fixture")]
        )

    async with stdio_client(parameters) as (reader, writer):
        async with ClientSession(reader, writer, list_roots_callback=roots) as session:
            _ = await session.initialize()
            binding = await _call(session, "session", operation="runtime_state_status")
            assert binding["project_root"] == str(root.resolve()), binding
            yield session


async def _call(
    session: ClientSession, tool: str, **arguments: object
) -> dict[str, object]:
    result = await session.call_tool(tool, arguments)
    raw = "\n".join(
        item.text for item in result.content if isinstance(item, TextContent)
    )
    assert not result.is_error, raw
    data = cast(dict[str, object], json.loads(raw))
    inner = data.get("result", data)
    return cast(
        dict[str, object], json.loads(inner) if isinstance(inner, str) else inner
    )


async def _record_pipeline(session: ClientSession) -> None:
    init = await _call(
        session, "pipeline_handoff", operation="init", pipeline="implement"
    )
    assert init["status"] == "ok", init
    result = await _call(
        session,
        "pipeline_handoff",
        operation="write",
        pipeline="implement",
        phase="select",
        data={"status": "passed"},
    )
    assert result["status"] == "ok", result


async def _read_timeline(session: ClientSession) -> dict[str, object]:
    return await _call(
        session,
        "manage_file",
        operation="memory_timeline",
        content=json.dumps({"subject": _LEGACY_SUBJECT, "as_of": "2026-12-03"}),
    )


async def _assert_runtime_not_stageable(root: Path, session: ClientSession) -> None:
    await _record_pipeline(session)
    assert (await _read_timeline(session))["total"] == 0
    assert experience_db_path(root).is_file()
    assert temporal_db_path(root).is_file()
    tracked = _git(root, "ls-files", "-z")
    untracked = _git(root, "ls-files", "--others", "--exclude-standard", "-z")
    stageable = _git(root, "add", "--dry-run", "--all")
    assert all(b".db" not in listing for listing in (tracked, untracked, stageable))


@pytest.mark.integration
@pytest.mark.parametrize("language", ["python", "swift"])
async def test_runtime_state_first_launch_is_invisible_to_git(
    tmp_path: Path, language: str
) -> None:
    _ = _git(tmp_path, "init", "-qb", "main")
    manifest = "pyproject.toml" if language == "python" else "Package.swift"
    _ = (tmp_path / manifest).write_text("# Synthetic language fixture\n")
    async with _connect(tmp_path) as session:
        await _assert_runtime_not_stageable(tmp_path, session)
        refused = await _call(
            session,
            "update_memory_bank",
            operation="log_append",
            operation_type="fix",
            title="Legacy caller",
        )
    assert refused["error"] == "Operations log retired"
    assert not (tmp_path / ".cortex/memory-bank/log.md").exists()
    assert not (tmp_path / ".gitignore").exists()


def _seed_legacy_timeline(root: Path) -> Path:
    path = legacy_database_path(root, RuntimeDatabase.TEMPORAL)
    TemporalMemoryStore(path).add_fact(
        TemporalFact(
            category=TemporalFactCategory.STATUS,
            subject=_LEGACY_SUBJECT,
            predicate="status",
            object="saved",
            valid_from="2026-10-01",
            source_file="roadmap.md",
            source_line=1,
        )
    )
    return path


def _seed_legacy_runtime(root: Path, monkeypatch: pytest.MonkeyPatch) -> list[Path]:
    _ = _git(root, "init", "-qb", "main")
    old_timeline = _seed_legacy_timeline(root)
    old_experience = legacy_database_path(root, RuntimeDatabase.EXPERIENCE)

    def legacy_experience(_root: Path) -> Path:
        return old_experience

    with monkeypatch.context() as scope:
        scope.setattr(
            "cortex.experience.recorder.experience_db_path", legacy_experience
        )
        assert record_phase_event(
            root, _SESSION_ID, "implement", "select", "passed", enabled=True
        )
    with closing(sqlite3.connect(old_experience)) as fixture_store:
        assert (
            fixture_store.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
        )
    _ = (root / "project.txt").write_text("base\n")
    _ = _git(root, "add", "--", "project.txt", str(old_timeline), str(old_experience))
    _commit_fixture(root, "Track the previous Cortex layout")
    return [old_timeline, old_experience]


async def _assert_legacy_state_reopened(session: ClientSession) -> None:
    assert (await _read_timeline(session))["total"] == 1
    resume = await _call(
        session, "pipeline_handoff", operation="resume", pipeline="implement"
    )
    assert resume["resumable"] is True, resume
    assert resume["completed_phases"] == ["select"], resume


async def _untrack_preserving_index(
    root: Path, session: ClientSession, old: list[Path]
) -> None:
    names = sorted(file.relative_to(root).as_posix() for file in old)
    original = [file.read_bytes() for file in old]
    _ = (root / "project.txt").write_text("unrelated staging\n")
    _ = _git(root, "add", "--", "project.txt")
    unrelated = _git(root, "ls-files", "--stage", "--", "project.txt")
    status = await _call(session, "session", operation="runtime_state_status")
    assert status["tracked_legacy_paths"] == names, status

    cleaned = await _call(session, "session", operation="runtime_state_untrack")
    assert (
        cleaned["status"] == "success" and cleaned["staged_deletions"] == names
    ), cleaned
    assert _git(root, "ls-files", "--stage", "--", "project.txt") == unrelated
    assert [file.read_bytes() for file in old] == original
    assert all(
        _git(root, "check-ignore", "--", name).decode().strip() == name
        for name in names
    )
    retry = await _call(session, "session", operation="runtime_state_untrack")
    assert retry["status"] == "success" and retry["staged_deletions"] == [], retry
    _ = _git(root, "restore", "--staged", "--", "project.txt")


def _assert_database_integrity(root: Path) -> None:
    for path in (temporal_db_path(root), experience_db_path(root)):
        with closing(sqlite3.connect(path)) as database:
            assert database.execute("PRAGMA integrity_check").fetchone() == ("ok",)


@pytest.mark.integration
async def test_runtime_state_upgrade_preserves_resume_and_fast_forward(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source, receiver = tmp_path / "source", tmp_path / "receiver"
    source.mkdir()
    receiver.mkdir()
    old = _seed_legacy_runtime(source, monkeypatch)
    _ = _git(receiver, "init", "-qb", "main")
    _ = _git(receiver, "fetch", "-q", str(source), "main")
    _ = _git(receiver, "merge", "--ff-only", "-q", "FETCH_HEAD")
    original_commit = _git(source, "rev-parse", "HEAD")

    async with _connect(source) as sender_session:
        await _assert_legacy_state_reopened(sender_session)
        await _untrack_preserving_index(source, sender_session, old)
    _commit_fixture(source, "Retire previous tracked runtime paths")
    assert _git(source, "rev-parse", "HEAD^") == original_commit

    async with _connect(receiver) as receiving_session:
        await _assert_legacy_state_reopened(receiving_session)
        await _record_pipeline(receiving_session)
        assert not _git(receiver, "diff", "--name-only", "--", ".cortex")
        _ = _git(receiver, "fetch", "-q", str(source), "main")
        _ = _git(receiver, "merge", "--ff-only", "-q", "FETCH_HEAD")
        assert (await _read_timeline(receiving_session))["total"] == 1

    assert _git(source, "rev-parse", "HEAD") == _git(receiver, "rev-parse", "HEAD")
    _assert_database_integrity(source)
    _assert_database_integrity(receiver)
