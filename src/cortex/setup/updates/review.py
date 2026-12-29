"""Bind one independently answerable request to each exact managed update."""

import sqlite3
from datetime import timedelta
from pathlib import Path

from cortex.core.runtime_state_git import project_state_key
from cortex.experience.decision_authority import Verdict, decision_time, verified_answer
from cortex.experience.decision_evidence import (
    DecisionRequest,
    DecisionSubject,
    ReviewInputs,
)
from cortex.experience.decision_store import (
    Refusal,
    ReviewEvent,
    ReviewState,
    decision_transaction,
    record_review_event,
    save_decision,
    stored_decision,
)
from cortex.experience.decisions import (
    DecisionCommand,
    DecisionOperation,
    process_decision,
)
from cortex.experience.update_review import UPDATE_PIPELINE
from cortex.experience.workflow_identity import digest
from cortex.setup.plugin_inventory import file_digest

from .source import ReviewRequired
from .state import Installation, Proposal, ReviewCheckpoint


def installation_key(home: Path, state: Installation) -> str:
    if home != home.resolve(strict=True) or state.bootstrap.parent != home:
        raise ValueError("Installation moved")
    return digest([project_state_key(home), project_state_key(state.source)])


def update_binding(home: Path, state: Installation, proposal: Proposal) -> str:
    # AI: Retry directories are disposable. The exact package and launch policy
    # must still match when the installer recovers a request after interruption.
    settings = state.model_dump(
        mode="json", include={"source", "bootstrap", "directories", "active", "policy"}
    )
    return digest(
        [
            installation_key(home, state),
            file_digest(state.bootstrap),
            settings,
            proposal.model_dump(mode="json", exclude={"candidate": {"wheel"}}),
        ]
    )


def _request(home: Path, state: Installation, proposal: Proposal) -> DecisionRequest:
    key = installation_key(home, state)
    subject = DecisionSubject(
        run_id=key,
        step_id="managed",
        attempt_id="update",
        action=UPDATE_PIPELINE,
        scope="codex:claude:" + key,
    )
    request = DecisionRequest.capture(
        state.source,
        UPDATE_PIPELINE,
        subject,
        ReviewInputs(expires_at=decision_time() + timedelta(days=30)),
        workflow_binding=update_binding(home, state, proposal),
    )
    return request.model_copy(update={"update": proposal.difference})


def _terminal(event: ReviewEvent) -> bool:
    return (
        event.state == ReviewState.CONSUMED
        and event.answer is not None
        and event.answer.verdict != Verdict.APPROVE
    )


def _register(db: sqlite3.Connection, request: DecisionRequest) -> DecisionRequest:
    row = db.execute(
        "SELECT request_id FROM decision_requests WHERE binding=? ORDER BY generation DESC LIMIT 1",
        (request.binding(),),
    ).fetchone()
    if row:
        saved = stored_decision(db, row[0])
        if not saved:
            raise ValueError("Missing managed update")
        old, event = saved
        if (
            old.workflow_binding == request.workflow_binding
            and event.state != ReviewState.INVALIDATED
            and (old.inputs.expires_at > decision_time() or _terminal(event))
        ):
            return old
        request = request.model_copy(
            update={"generation": old.generation + 1, "previous_id": old.request_id}
        )
        record_review_event(
            db,
            old.request_id,
            ReviewEvent(state=ReviewState.SUPERSEDED, successor=request.request_id),
        )
    save_decision(db, request)
    return request


def request_update(home: Path, state: Installation, proposal: Proposal) -> None:
    with decision_transaction(state.source) as db:
        request = _register(db, _request(home, state, proposal))
    state.pending = None
    state.review = ReviewCheckpoint(
        request_id=request.request_id,
        request_digest=request.fingerprint(),
        proposal=proposal,
    )


def _matching(
    db: sqlite3.Connection, home: Path, state: Installation, review: ReviewCheckpoint
) -> tuple[DecisionRequest, ReviewEvent]:
    saved = stored_decision(db, review.request_id)
    if (
        not saved
        or saved[0].fingerprint() != review.request_digest
        or saved[0].subject.run_id != installation_key(home, state)
        or saved[0].update != review.proposal.difference
        or saved[0].pipeline != UPDATE_PIPELINE
        or saved[1].state == ReviewState.SUPERSEDED
    ):
        raise ValueError("Unrelated managed review")
    return saved


def retire_review(home: Path, state: Installation, review: ReviewCheckpoint) -> None:
    with decision_transaction(state.source) as db:
        request, event = _matching(db, home, state, review)
        if event.state in (ReviewState.PENDING, ReviewState.ANSWERED):
            record_review_event(
                db,
                request.request_id,
                ReviewEvent(state=ReviewState.INVALIDATED, reason=Refusal.DRIFT),
            )
    state.review = None


def _response(
    db: sqlite3.Connection,
    state: Installation,
    request: DecisionRequest,
    event: ReviewEvent,
) -> ReviewEvent:
    if event.state != ReviewState.ANSWERED:
        return event
    command = DecisionCommand(
        command=DecisionOperation.CONSUME,
        subject=request.subject,
        request_id=request.request_id,
    )
    _ = process_decision(
        db,
        state.source,
        UPDATE_PIPELINE,
        command,
        workflow_binding=request.workflow_binding,
    )
    result = stored_decision(db, request.request_id)
    if not result:
        raise ValueError("Missing reviewed response")
    return result[1]


def poll_review(home: Path, state: Installation, review: ReviewCheckpoint) -> bool:
    """Advance only an independently verified approval for this installation."""
    with decision_transaction(state.source) as db:
        request, event = _matching(db, home, state, review)
        if request.workflow_binding != update_binding(home, state, review.proposal):
            raise ReviewRequired(
                "installation changed: review required", review.proposal
            )
        if not _terminal(event) and request.inputs.expires_at <= decision_time():
            raise ReviewRequired("expired: review required", review.proposal)
        event = _response(db, state, request, event)
    if event.state == ReviewState.INVALIDATED:
        raise ReviewRequired("invalidated: review required", review.proposal)
    if event.state == ReviewState.PENDING:
        state.outcome = "waiting for operator decision"
        return False
    if not event.answer or not event.receipt:
        raise ValueError("Missing answer")
    if event.answer.verdict == Verdict.APPROVE:
        return True
    state.outcome = (
        "rejected"
        if event.answer.verdict == Verdict.REJECT
        else "deferred for revision"
    )
    return False


def verify_approval(home: Path, state: Installation, review: ReviewCheckpoint) -> None:
    with decision_transaction(state.source) as db:
        request, event = _matching(db, home, state, review)
        if (
            request.workflow_binding != update_binding(home, state, review.proposal)
            or request.inputs.expires_at <= decision_time()
            or event.state != ReviewState.CONSUMED
            or not event.receipt
            or not event.answer
            or event.answer.verdict != Verdict.APPROVE
            or verified_answer(state.source, request.request_id, request.fingerprint())
            != event.answer
        ):
            raise PermissionError("Missing current approval")
