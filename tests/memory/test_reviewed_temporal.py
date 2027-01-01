"""Reviewed effective dates must remain distinct from observation dates."""

from __future__ import annotations

import json
import sqlite3
import subprocess
from pathlib import Path

import pytest

from cortex.core.reviewed_git_source import (
    ReviewedSourceUnavailable,
    read_reviewed_bytes,
    reviewed_revision,
)
from cortex.core.runtime_state import temporal_db_path
from cortex.memory.temporal_indexer import TemporalIndexer
from cortex.memory.temporal_store import (
    TemporalFact,
    TemporalFactCategory,
    TemporalMemoryStore,
)
from cortex.memory.timeline import MemoryTimelineInput, memory_timeline_handle


def _git(root: Path, *args: str) -> None:
    _ = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _init(root: Path) -> None:
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "fixture@example.invalid")
    _git(root, "config", "user.name", "Fixture")


def _record(
    identity: str, value: str, effective: str | None, previous: str | None = None
) -> dict[str, object]:
    return {
        "id": identity,
        "category": "decision",
        "subject": "entry",
        "predicate": "mode",
        "object": value,
        "effective_on": effective,
        "recorded_on": "2026-04-15",
        "supersedes": previous,
    }


def _document(
    root: Path, records: list[dict[str, object]], *, commit: bool = True
) -> Path:
    path = root / ".cortex/memory-bank/reviewed-decisions.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(
        "# Reviewed decisions\n\n```cortex-temporal\n"
        + json.dumps({"records": records})
        + "\n```\n",
        encoding="utf-8",
    )
    if commit:
        _git(root, "add", ".cortex/memory-bank/reviewed-decisions.md")
        _git(root, "commit", "-qm", "Review decisions")
    return path


def test_reviewed_recurrence_and_rebuild(tmp_path: Path) -> None:
    _init(tmp_path)
    _ = _document(
        tmp_path,
        [
            _record("a1", "A", "2026-01-01"),
            _record("b", "B", "2026-02-01", "a1"),
            _record("a2", "A", "2026-03-01", "b"),
        ],
    )
    for day, value in (("2026-01-31", "A"), ("2026-02-01", "B"), ("2026-03-01", "A")):
        result = memory_timeline_handle(
            MemoryTimelineInput(subject="entry", as_of=day), tmp_path
        )
        assert [fact.object for fact in result.facts] == [value]
        assert result.facts[0].recorded_on == "2026-04-15"
        assert result.facts[0].source_sha256
    all_input = MemoryTimelineInput(
        subject="entry", show_invalidated=True, as_of="2026-04-01"
    )
    first = memory_timeline_handle(all_input, tmp_path)
    temporal_db_path(tmp_path).unlink()
    second = memory_timeline_handle(all_input, tmp_path)
    assert first.model_dump() == second.model_dump()
    assert len(first.facts) == 3


def test_dirty_edit_and_unknown_date_never_become_authoritative(
    tmp_path: Path,
) -> None:
    _init(tmp_path)
    _ = _document(tmp_path, [_record("a1", "A", "2026-01-01")])
    assert (
        len(
            memory_timeline_handle(MemoryTimelineInput(subject="entry"), tmp_path).facts
        )
        == 1
    )
    _ = _document(
        tmp_path,
        [_record("a1", "A", "2026-01-01"), _record("b", "B", None, "a1")],
        commit=False,
    )
    dirty = memory_timeline_handle(MemoryTimelineInput(subject="entry"), tmp_path)
    assert not dirty.facts and dirty.review_issues
    _git(tmp_path, "add", ".cortex/memory-bank/reviewed-decisions.md")
    _git(tmp_path, "commit", "-qm", "Review uncertain transition")
    unknown = memory_timeline_handle(MemoryTimelineInput(subject="entry"), tmp_path)
    assert not unknown.facts and unknown.review_issues


def test_contradictory_successors_are_visible_not_selected(tmp_path: Path) -> None:
    _init(tmp_path)
    _ = _document(
        tmp_path,
        [
            _record("a1", "A", "2026-01-01"),
            _record("b", "B", "2026-02-01", "a1"),
            _record("c", "C", "2026-03-01", "a1"),
        ],
    )
    result = memory_timeline_handle(MemoryTimelineInput(subject="entry"), tmp_path)
    assert not result.facts
    assert result.review_issues


def test_legacy_recurrence(tmp_path: Path) -> None:
    store = TemporalMemoryStore(tmp_path / "temporal.db")
    for value, first, last in (
        ("A", "2026-01-01", "2026-02-01"),
        ("B", "2026-02-01", "2026-03-01"),
        ("A", "2026-03-01", None),
    ):
        store.add_fact(
            TemporalFact(
                category=TemporalFactCategory.STATUS,
                subject="legacy",
                predicate="state",
                object=value,
                valid_from=first,
                valid_to=last,
                source_file="roadmap.md",
                source_line=1,
            )
        )
    assert [
        fact.object for fact in store.query_as_of("2026-03-01", subject="legacy")
    ] == ["A"]


def test_legacy_completed_event_is_visible_only_on_its_date(tmp_path: Path) -> None:
    store = TemporalMemoryStore(tmp_path / "temporal.db")
    store.add_fact(
        TemporalFact(
            category=TemporalFactCategory.STATUS,
            subject="event",
            predicate="completed",
            object="true",
            valid_from="2026-01-05",
            valid_to="2026-01-05",
            source_file="activeContext.md",
            source_line=1,
        )
    )
    assert len(store.query_as_of("2026-01-05", subject="event")) == 1
    assert not store.query_as_of("2026-01-06", subject="event")


def test_reviewed_invalidation_cannot_change_canonical_decision(tmp_path: Path) -> None:
    _init(tmp_path)
    _ = _document(tmp_path, [_record("a1", "A", "2026-01-01")])
    query = MemoryTimelineInput(subject="entry", as_of="2026-04-01")
    first = memory_timeline_handle(query, tmp_path)
    store = TemporalMemoryStore(temporal_db_path(tmp_path))
    assert not store.invalidate("entry", "mode", "A", "2026-03-01")
    assert memory_timeline_handle(query, tmp_path) == first


def test_duplicate_record_ids_and_same_day_transition_are_rejected(
    tmp_path: Path,
) -> None:
    _init(tmp_path)
    _ = _document(
        tmp_path,
        [_record("a", "A", "2026-01-01"), _record("a", "B", "2026-02-01", "a")],
    )
    query = MemoryTimelineInput(subject="entry")
    duplicate = memory_timeline_handle(query, tmp_path)
    assert not duplicate.facts and duplicate.review_issues
    _ = _document(
        tmp_path,
        [_record("a", "A", "2026-01-01"), _record("b", "B", "2026-01-01", "a")],
    )
    simultaneous = memory_timeline_handle(query, tmp_path)
    assert not simultaneous.facts and simultaneous.review_issues


def test_untracked_reviewed_source_never_becomes_authority(tmp_path: Path) -> None:
    _init(tmp_path)
    base = tmp_path / "AGENTS.md"
    _ = base.write_text("# Fixture\n")
    _git(tmp_path, "add", "AGENTS.md")
    _git(tmp_path, "commit", "-qm", "Review fixture")
    _ = _document(tmp_path, [_record("a", "A", "2026-01-01")], commit=False)
    result = memory_timeline_handle(MemoryTimelineInput(subject="entry"), tmp_path)
    assert not result.facts and result.review_issues


def test_direct_insert_cannot_publish_reviewed_decision(tmp_path: Path) -> None:
    store = TemporalMemoryStore(tmp_path / "temporal.db")
    fact = TemporalFact(
        category=TemporalFactCategory.DECISION,
        subject="entry",
        predicate="mode",
        object="fabricated",
        valid_from="2026-01-01",
        source_file="draft.md",
        source_line=1,
    )
    with pytest.raises(ValueError, match="canonical document"):
        store.add_fact(fact)
    assert not store.all_facts()


def test_distinct_dated_requirements(tmp_path: Path) -> None:
    """Exercise separate dated requirements with redacted example values."""
    _init(tmp_path)
    storage = _record("storage", "separate copies", "2026-12-30")
    storage.update(
        subject="storage-service", predicate="storage", recorded_on="2026-12-30"
    )
    pause = _record("pause", "retain history during pause", "2026-12-31")
    pause.update(
        subject="storage-service",
        predicate="pause",
        category="constraint",
        recorded_on="2026-12-31",
    )
    _ = _document(tmp_path, [storage, pause])
    cases: tuple[tuple[str, set[str]], ...] = (
        ("2026-12-29", set()),
        ("2026-12-30", {"storage"}),
        ("2026-12-31", {"storage", "pause"}),
    )
    for day, expected in cases:
        result = memory_timeline_handle(
            MemoryTimelineInput(subject="storage-service", as_of=day), tmp_path
        )
        assert {fact.predicate for fact in result.facts} == expected
        assert not result.review_issues


def test_legacy_schema_migrates_without_changing_observation(tmp_path: Path) -> None:
    path = tmp_path / "temporal.db"
    with sqlite3.connect(path) as con:
        _ = con.execute(
            """CREATE TABLE memory_facts (
            id TEXT PRIMARY KEY, category TEXT, subject TEXT, predicate TEXT,
            object TEXT, valid_from TEXT, valid_to TEXT, source_file TEXT,
            source_line INTEGER, created_at TEXT)"""
        )
        _ = con.execute(
            "INSERT INTO memory_facts VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                "old",
                "status",
                "legacy",
                "state",
                "pending",
                "2026-01-01",
                None,
                "roadmap.md",
                1,
                "2026-01-01",
            ),
        )
    store = TemporalMemoryStore(path)
    fact = store.query_as_of("2026-01-02")[0]
    assert fact.object == "pending" and fact.recorded_on is None
    assert fact.source_sha256 is None and fact.record_id is None
    with pytest.raises(ValueError, match="source evidence"):
        store.replace_reviewed([fact])
    assert TemporalMemoryStore(path).query_as_of("2026-01-02") == [fact]


def test_repeated_legacy_observations_are_idempotent(tmp_path: Path) -> None:
    store = TemporalMemoryStore(tmp_path / "temporal.db")
    first = TemporalFact(
        category=TemporalFactCategory.STATUS,
        subject="task",
        predicate="state",
        object="pending",
        valid_from="2026-01-01",
        valid_to="2026-02-01",
        source_file="roadmap.md",
        source_line=1,
    )
    second = first.model_copy(update={"valid_from": "2026-03-01", "valid_to": None})
    later = second.model_copy(update={"valid_from": "2026-03-02"})
    event = first.model_copy(
        update={"predicate": "completed", "object": "true", "valid_to": "2026-01-01"}
    )
    for fact in (first, second, later, event, event):
        store.add_fact(fact)
    assert len(store.all_facts()) == 3


def test_indexer_refreshes_explicit_document_and_rejects_invalid_date(
    tmp_path: Path,
) -> None:
    _init(tmp_path)
    path = _document(tmp_path, [_record("a1", "A", "2026-01-01")])
    store = TemporalMemoryStore(temporal_db_path(tmp_path))
    assert TemporalIndexer(store, tmp_path).index_file(path) == 0
    assert len(store.current_facts()) == 1
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        _ = memory_timeline_handle(MemoryTimelineInput(as_of="20260101"), tmp_path)


@pytest.mark.parametrize(
    "contents", ["# No record block", "\x00", "~~~cortex-temporal\n{}\n~~~"]
)
def test_malformed_committed_source_has_no_reviewed_facts(
    tmp_path: Path, contents: str
) -> None:
    _init(tmp_path)
    path = _document(tmp_path, [_record("a1", "A", "2026-01-01")])
    _ = path.write_text(contents)
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "Replace document")
    result = memory_timeline_handle(MemoryTimelineInput(subject="entry"), tmp_path)
    assert not result.facts and result.review_issues


def test_missing_first_predecessor_blocks_only_affected_relation(
    tmp_path: Path,
) -> None:
    _init(tmp_path)
    independent = _record("second", "C", "2026-02-01")
    independent.update(predicate="policy")
    _ = _document(
        tmp_path, [_record("first", "A", "2026-01-01", "absent"), independent]
    )
    result = memory_timeline_handle(MemoryTimelineInput(subject="entry"), tmp_path)
    assert [fact.predicate for fact in result.facts] == ["policy"]
    assert len(result.review_issues) == 1


def test_reviewed_source_stays_within_canonical_root(tmp_path: Path) -> None:
    _init(tmp_path)
    path = _document(tmp_path, [_record("a1", "A", "2026-01-01")])
    revision = reviewed_revision(tmp_path)
    with pytest.raises(ReviewedSourceUnavailable, match="escaped"):
        _ = read_reviewed_bytes(tmp_path, revision, "../outside.md")
    with pytest.raises(ReviewedSourceUnavailable, match="Git root"):
        _ = reviewed_revision(path.parent)
    with pytest.raises(ReviewedSourceUnavailable, match="regular project file"):
        _ = read_reviewed_bytes(tmp_path, revision, "missing.md")
    _ = path.write_bytes(b"x" * (2 * 1024 * 1024 + 1))
    with pytest.raises(ReviewedSourceUnavailable, match="too large"):
        _ = read_reviewed_bytes(
            tmp_path, revision, path.relative_to(tmp_path).as_posix()
        )
