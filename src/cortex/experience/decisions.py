"""Serialized decision transitions. This module never executes the reviewed action."""

import json
import sqlite3
import subprocess
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from cortex.core.runtime_state_git import project_state_key
from cortex.experience import decision_authority as authority
from cortex.experience.decision_authority import DecisionId
from cortex.experience.decision_evidence import (
    DecisionRequest,
    DecisionSubject,
    ReviewInputs,
    ReviewManifest,
)
from cortex.experience.decision_store import (
    Refusal,
    ReviewEvent,
    ReviewState,
    decision_transaction,
    record_refusal,
    record_review_event,
    save_decision,
    stored_decision,
)
from cortex.experience.models import new_experience_id
from cortex.experience.update_review import UPDATE_PIPELINE


class DecisionOperation(StrEnum):
    CREATE = "create"
    STATUS = "status"
    SUBMIT = "submit"
    CONSUME = "consume"
    REFRESH = "refresh"
    REVISE = "revise"
    FEEDBACK = "feedback"


class DecisionCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    command: DecisionOperation
    subject: DecisionSubject
    request_id: DecisionId | None = None
    inputs: ReviewInputs | None = None

    def permits_binding(self, request: DecisionRequest, binding: str | None) -> bool:
        return (
            self.command in (DecisionOperation.STATUS, DecisionOperation.SUBMIT)
            or request.workflow_binding == binding
        )


def _public_record(request: DecisionRequest, event: ReviewEvent) -> str:
    # AI: Public status cannot recover a receipt or reveal review material.
    return json.dumps(
        {
            "status": "ok",
            "request_id": request.request_id,
            "request_digest": request.fingerprint(),
            "state": event.state,
            "round": request.round,
            "generation": request.generation,
            "expires_at": request.inputs.expires_at.isoformat(),
            "verdict": event.answer.verdict if event.answer else None,
            "reason": event.reason,
            "successor": event.successor,
        }
    )


def _refuse(connection: sqlite3.Connection, request_id: str, reason: Refusal) -> str:
    record_refusal(connection, request_id, reason)
    return json.dumps({"status": "error", "error": reason})


def _invalidate(
    connection: sqlite3.Connection, request_id: str, reason: Refusal
) -> str:
    event = ReviewEvent(state=ReviewState.INVALIDATED, reason=reason)
    record_review_event(connection, request_id, event)
    return _refuse(connection, request_id, reason)


def _stale(root: Path, request: DecisionRequest) -> Refusal | None:
    if request.inputs.expires_at <= authority.decision_time():
        return Refusal.EXPIRED
    try:
        if ReviewManifest.capture(root, request.inputs) != request.manifest:
            return Refusal.DRIFT
    except (OSError, ValueError, subprocess.SubprocessError):
        return Refusal.DRIFT
    return None


def _resolve_answer(
    connection: sqlite3.Connection,
    root: Path,
    request: DecisionRequest,
    current: ReviewEvent,
    operation: DecisionOperation,
) -> str:
    key = request.request_id
    consume = operation == DecisionOperation.CONSUME
    expected = ReviewState.ANSWERED if consume else ReviewState.PENDING
    if current.state != expected:
        return _refuse(connection, key, Refusal.INACTIVE)
    if reason := _stale(root, request):
        return _invalidate(connection, key, reason)
    try:
        answer = authority.verified_answer(root, key, request.fingerprint())
    except PermissionError:
        if consume:
            return _invalidate(connection, key, Refusal.REVOKED)
        return _refuse(connection, key, Refusal.UNTRUSTED)
    if request.inputs.expires_at <= authority.decision_time():
        return _invalidate(connection, key, Refusal.EXPIRED)
    if consume and current.answer != answer:
        return _invalidate(connection, key, Refusal.REVOKED)
    return _record_answer(connection, request, answer, consume)


def _record_answer(
    connection: sqlite3.Connection,
    request: DecisionRequest,
    answer: authority.Answer,
    consume: bool,
) -> str:
    key = request.request_id
    event = ReviewEvent(
        state=ReviewState.CONSUMED if consume else ReviewState.ANSWERED,
        answer=answer,
        receipt=new_experience_id() if consume else None,
    )
    record_review_event(connection, key, event)
    if event.receipt:
        return json.dumps(
            {
                "status": "ok",
                "request_id": key,
                "verdict": answer.verdict,
                "receipt": event.receipt,
            }
        )
    return _public_record(request, event)


def _read_feedback(
    connection: sqlite3.Connection,
    root: Path,
    request: DecisionRequest,
    event: ReviewEvent,
) -> str:
    key = request.request_id
    if event.answer and event.state in (ReviewState.ANSWERED, ReviewState.CONSUMED):
        try:
            if _stale(root, request) is None:
                text = authority.protected_feedback(
                    root, key, request.fingerprint(), event.answer
                )
                return json.dumps({"status": "ok", "feedback": text})
        except PermissionError:
            return _refuse(connection, key, Refusal.PRIVATE)
    return _refuse(connection, key, Refusal.PRIVATE)


def _can_replace(
    root: Path, request: DecisionRequest, event: ReviewEvent, revision: bool
) -> bool:
    if revision:
        return (
            event.state == ReviewState.CONSUMED
            and event.answer is not None
            and event.answer.verdict == authority.Verdict.REVISE
        )
    # AI: Refresh cannot discard a current rejection or skip a revision round.
    if event.state == ReviewState.ANSWERED:
        return _stale(root, request) is not None
    return event.state in (ReviewState.PENDING, ReviewState.INVALIDATED)


def _replace_review(
    connection: sqlite3.Connection,
    root: Path,
    request: DecisionRequest,
    event: ReviewEvent,
    command: DecisionCommand,
) -> str:
    revision = command.command == DecisionOperation.REVISE
    if not _can_replace(root, request, event, revision):
        return _refuse(connection, request.request_id, Refusal.INACTIVE)
    inputs = command.inputs or request.inputs
    if (
        inputs.model_copy(update={"expires_at": request.inputs.expires_at})
        != request.inputs
    ):
        return _refuse(connection, request.request_id, Refusal.MISMATCH)
    successor = DecisionRequest.capture(
        root, request.pipeline, request.subject, inputs, request, revision=revision
    )
    # AI: A failed successor insert must also roll back the prior invalidation.
    replaced = ReviewEvent(
        state=ReviewState.SUPERSEDED,
        successor=successor.request_id,
        reason=event.reason,
    )
    record_review_event(connection, request.request_id, replaced)
    save_decision(connection, successor)
    return _public_record(successor, ReviewEvent(state=ReviewState.PENDING))


def _existing_decision(
    connection: sqlite3.Connection,
    root: Path,
    request: DecisionRequest,
    event: ReviewEvent,
    command: DecisionCommand,
) -> str:
    if command.command in (DecisionOperation.REFRESH, DecisionOperation.REVISE):
        return _replace_review(connection, root, request, event, command)
    if command.inputs is not None:
        raise ValueError("Unexpected review inputs")
    if command.command == DecisionOperation.STATUS:
        return _public_record(request, event)
    if command.command == DecisionOperation.FEEDBACK:
        return _read_feedback(connection, root, request, event)
    return _resolve_answer(connection, root, request, event, command.command)


def process_decision(
    connection: sqlite3.Connection,
    root: Path,
    pipeline: str,
    command: DecisionCommand,
    *,
    workflow_binding: str | None = None,
) -> str:
    """Caller holds the project write transaction until any dependent writes finish."""
    key = command.request_id
    if command.command == DecisionOperation.CREATE:
        if key or command.inputs is None or pipeline == UPDATE_PIPELINE:
            raise ValueError("Expected only review inputs")
        request = DecisionRequest.capture(
            root, pipeline, command.subject, command.inputs
        )
        save_decision(connection, request)
        return _public_record(request, ReviewEvent(state=ReviewState.PENDING))
    if key is None:
        raise ValueError("Expected only a decision reference")
    saved = stored_decision(connection, key)
    if saved is None:
        return _refuse(connection, key, Refusal.UNKNOWN)
    request, event = saved
    if (
        not command.permits_binding(request, workflow_binding)
        or request.project != project_state_key(root)
        or request.pipeline != pipeline
        or request.subject != command.subject
    ):
        return _refuse(connection, key, Refusal.MISMATCH)
    return _existing_decision(connection, root, request, event, command)


def op_decision(root: Path, pipeline: str, data: str | None) -> str:
    """Publish a result only after the transaction durably commits."""
    try:
        command = DecisionCommand.model_validate_json(data or "{}")
        root = root.resolve(strict=True)
        with decision_transaction(root) as connection:
            result = process_decision(connection, root, pipeline, command)
        return result
    except (ValueError, OSError, sqlite3.Error, subprocess.SubprocessError):
        # AI: Validation errors may contain private material or untrusted input.
        return json.dumps(
            {"status": "error", "error": "invalid_or_unavailable_decision"}
        )
