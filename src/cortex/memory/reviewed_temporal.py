"""Derive temporal decisions from explicit, committed project evidence."""

from __future__ import annotations

import hashlib
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Literal

from markdown_it import MarkdownIt
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from cortex.core.reviewed_git_source import (
    ReviewedSourceUnavailable,
    read_reviewed_bytes,
    reviewed_revision,
)
from cortex.memory.temporal_store import (
    TemporalFact,
    TemporalFactCategory,
    TemporalMemoryStore,
)

REVIEWED_DOCUMENT = ".cortex/memory-bank/reviewed-decisions.md"
_FENCE = "cortex-temporal"


class ReviewedRecord(BaseModel):
    """An explicit decision transition with distinct effective and record dates."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    id: str = Field(pattern=r"^[a-z][a-z0-9-]{0,63}$")
    category: Literal["decision", "constraint", "preference"]
    subject: str = Field(min_length=1, max_length=240, pattern=r"\S")
    predicate: str = Field(min_length=1, max_length=240, pattern=r"\S")
    object: str = Field(min_length=1, max_length=4000, pattern=r"\S")
    effective_on: date | None
    recorded_on: date
    supersedes: str | None = None

    def key(self) -> tuple[str, str, str]:
        return self.category, self.subject, self.predicate


class ReviewedDocument(BaseModel):
    """Finite canonical records, not inferred prose."""

    model_config = ConfigDict(extra="forbid")
    records: list[ReviewedRecord] = Field(max_length=1000)


class ReviewIssue(BaseModel):
    """A reason that a reviewed source or decision cannot establish validity."""

    category: str | None = None
    subject: str | None = None
    predicate: str | None = None
    reason: str


def _load(root: Path) -> tuple[ReviewedDocument, str, int]:
    raw = read_reviewed_bytes(root, reviewed_revision(root), REVIEWED_DOCUMENT)
    if b"\x00" in raw:
        raise ValueError("Invalid reviewed document")
    blocks = [
        token
        for token in MarkdownIt("commonmark").parse(raw.decode("utf-8"))
        if token.type == "fence" and token.level == 0 and token.info.strip() == _FENCE
    ]
    if len(blocks) != 1 or blocks[0].map is None:
        raise ValueError("Expected exactly one reviewed temporal record block")
    block = blocks[0]
    assert block.map is not None
    return (
        ReviewedDocument.model_validate_json(block.content),
        hashlib.sha256(raw).hexdigest(),
        block.map[0] + 1,
    )


def _chain_error(records: list[ReviewedRecord]) -> str | None:
    if any(item.effective_on is None for item in records):
        return "Unknown effective date; validity cannot be established"
    previous: ReviewedRecord | None = None
    for item in records:
        if previous is None:
            if item.supersedes is not None:
                return "Initial record refers to an absent predecessor"
        elif item.supersedes != previous.id:
            return "Conflicting or missing explicit successor"
        elif item.effective_on == previous.effective_on:
            return "Conflicting transitions on one effective date"
        previous = item
    return None


def _to_fact(
    record: ReviewedRecord, successor: ReviewedRecord | None, digest: str, line: int
) -> TemporalFact:
    assert record.effective_on is not None
    return TemporalFact(
        category=TemporalFactCategory(record.category),
        subject=record.subject,
        predicate=record.predicate,
        object=record.object,
        valid_from=record.effective_on.isoformat(),
        valid_to=(
            successor.effective_on.isoformat()
            if successor is not None and successor.effective_on
            else None
        ),
        source_file=REVIEWED_DOCUMENT,
        source_line=line,
        created_at=record.recorded_on.isoformat(),
        recorded_on=record.recorded_on.isoformat(),
        source_sha256=digest,
        record_id=record.id,
    )


def _compile(
    document: ReviewedDocument, digest: str, line: int
) -> tuple[list[TemporalFact], list[ReviewIssue]]:
    if len({record.id for record in document.records}) != len(document.records):
        return [], [ReviewIssue(reason="Duplicate reviewed record identity")]
    groups: dict[tuple[str, str, str], list[ReviewedRecord]] = defaultdict(list)
    for record in document.records:
        groups[record.key()].append(record)
    facts: list[TemporalFact] = []
    issues: list[ReviewIssue] = []
    for key, records in sorted(groups.items()):
        ordered = sorted(
            records, key=lambda item: (item.effective_on or date.min, item.id)
        )
        if error := _chain_error(ordered):
            issues.append(
                ReviewIssue(
                    category=key[0], subject=key[1], predicate=key[2], reason=error
                )
            )
            continue
        for index, record in enumerate(ordered):
            next_record = ordered[index + 1] if index + 1 < len(ordered) else None
            facts.append(_to_fact(record, next_record, digest, line))
    return facts, issues


def refresh_reviewed_temporal(
    root: Path, store: TemporalMemoryStore
) -> list[ReviewIssue]:
    """Rebuild reviewed intervals from the exact committed source; surface ambiguity."""
    root = root.resolve()
    path = root / REVIEWED_DOCUMENT
    if not path.exists() and not path.is_symlink():
        store.replace_reviewed([])
        return []
    try:
        document, digest, line = _load(root)
        facts, issues = _compile(document, digest, line)
    except ReviewedSourceUnavailable as error:
        facts, issues = [], [ReviewIssue(reason=str(error))]
    except (ValidationError, UnicodeError, ValueError):
        facts, issues = [], [ReviewIssue(reason="Invalid reviewed temporal document")]
    store.replace_reviewed(facts)
    return issues
