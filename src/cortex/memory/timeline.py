"""Temporal memory timeline query helpers."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from pydantic import BaseModel, Field

from cortex.core.runtime_state import temporal_db_path
from cortex.memory.reviewed_temporal import ReviewIssue, refresh_reviewed_temporal
from cortex.memory.temporal_store import (
    TemporalFact,
    TemporalFactCategory,
    TemporalMemoryStore,
)


class MemoryTimelineInput(BaseModel):
    subject: str | None = None
    category: TemporalFactCategory | None = None
    as_of: str | None = None
    show_invalidated: bool = False


class MemoryTimelineResult(BaseModel):
    facts: list[TemporalFact]
    queried_as_of: str
    total: int
    review_issues: list[ReviewIssue] = Field(
        default_factory=lambda: list[ReviewIssue]()
    )


def _resolve_as_of(value: str | None) -> str:
    if value is None:
        return date.today().isoformat()
    normalized = date.fromisoformat(value).isoformat()
    if normalized != value:
        raise ValueError("as_of requires YYYY-MM-DD")
    return normalized


def memory_timeline_handle(
    input_data: MemoryTimelineInput, project_root: Path
) -> MemoryTimelineResult:
    store = TemporalMemoryStore(temporal_db_path(project_root))
    as_of = _resolve_as_of(input_data.as_of)
    issues = refresh_reviewed_temporal(project_root, store)
    if input_data.show_invalidated:
        facts = store.all_facts(
            subject=input_data.subject, category=input_data.category
        )
    else:
        facts = store.query_as_of(
            date=as_of, subject=input_data.subject, category=input_data.category
        )
    return MemoryTimelineResult(
        facts=facts, queried_as_of=as_of, total=len(facts), review_issues=issues
    )
