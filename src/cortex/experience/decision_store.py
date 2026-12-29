"""Append-only review requests and transitions in the project's runtime store."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from enum import StrEnum
from pathlib import Path

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from cortex.core.runtime_state import experience_db_path
from cortex.experience.decision_authority import Answer, DecisionId, decision_time
from cortex.experience.decision_evidence import DecisionRequest

_REQUESTS = """
CREATE TABLE IF NOT EXISTS decision_requests (
    request_id TEXT PRIMARY KEY,
    binding TEXT NOT NULL,
    generation INTEGER NOT NULL,
    body TEXT NOT NULL,
    checksum TEXT NOT NULL,
    UNIQUE (binding, generation)
)"""
_EVENTS = """
CREATE TABLE IF NOT EXISTS decision_events (
    sequence INTEGER PRIMARY KEY,
    request_id TEXT NOT NULL REFERENCES decision_requests(request_id),
    state TEXT NOT NULL,
    receipt TEXT UNIQUE,
    body TEXT NOT NULL,
    UNIQUE (request_id, state)
)"""
_REFUSALS = """
CREATE TABLE IF NOT EXISTS decision_refusals (
    request_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    PRIMARY KEY (request_id, reason)
)"""


class ReviewState(StrEnum):
    PENDING = "pending"
    ANSWERED = "answered"
    CONSUMED = "consumed"
    INVALIDATED = "invalidated"
    SUPERSEDED = "superseded"


class Refusal(StrEnum):
    UNKNOWN = "unknown_request"
    MISMATCH = "subject_mismatch"
    UNTRUSTED = "unverified_answer"
    REVOKED = "authority_changed"
    EXPIRED = "expired"
    DRIFT = "evidence_changed"
    INACTIVE = "inactive_request"
    PRIVATE = "restricted_feedback"


class ReviewEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    state: ReviewState
    observed_at: AwareDatetime = Field(default_factory=decision_time)
    answer: Answer | None = None
    receipt: DecisionId | None = None
    successor: DecisionId | None = None
    reason: Refusal | None = None


@contextmanager
def decision_transaction(root: Path) -> Iterator[sqlite3.Connection]:
    path = experience_db_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection, connection:
        _ = connection.execute("PRAGMA foreign_keys=ON")
        # AI: Serialize the read and authority check with the single-use write.
        _ = connection.execute("BEGIN IMMEDIATE")
        for statement in (_REQUESTS, _EVENTS, _REFUSALS):
            _ = connection.execute(statement)
        yield connection


def record_review_event(
    connection: sqlite3.Connection, request_id: str, event: ReviewEvent
) -> None:
    _ = connection.execute(
        "INSERT INTO decision_events(request_id,state,receipt,body) VALUES (?,?,?,?)",
        (request_id, event.state, event.receipt, event.model_dump_json()),
    )


def save_decision(connection: sqlite3.Connection, request: DecisionRequest) -> None:
    _ = connection.execute(
        "INSERT INTO decision_requests(request_id,binding,generation,body,checksum) "
        + "VALUES (?,?,?,?,?)",
        (
            request.request_id,
            request.binding(),
            request.generation,
            request.model_dump_json(),
            request.fingerprint(),
        ),
    )
    record_review_event(
        connection, request.request_id, ReviewEvent(state=ReviewState.PENDING)
    )


def stored_decision(
    connection: sqlite3.Connection, request_id: str
) -> tuple[DecisionRequest, ReviewEvent] | None:
    row = connection.execute(
        "SELECT r.body,r.checksum,e.body,r.generation,e.state, "
        + "(SELECT MAX(generation) FROM decision_requests WHERE binding=r.binding) "
        + "FROM decision_requests r "
        + "JOIN decision_events e USING(request_id) WHERE request_id=? "
        + "ORDER BY e.sequence DESC LIMIT 1",
        (request_id,),
    ).fetchone()
    if row is None:
        return None
    request = DecisionRequest.model_validate_json(row[0])
    if request.request_id != request_id or request.fingerprint() != row[1]:
        raise ValueError("Invalid decision evidence")
    event = ReviewEvent.model_validate_json(row[2])
    superseded = event.state == ReviewState.SUPERSEDED
    if (
        request.generation != row[3]
        or event.state != row[4]
        or superseded != (row[3] < row[5])
    ):
        raise ValueError("Inconsistent decision generation")
    return request, event


def record_refusal(
    connection: sqlite3.Connection, request_id: str, reason: Refusal
) -> None:
    # AI: A retry storm records at most one row per bounded reason and request.
    _ = connection.execute(
        "INSERT OR IGNORE INTO decision_refusals VALUES (?,?,?)",
        (request_id, reason, decision_time().isoformat()),
    )
