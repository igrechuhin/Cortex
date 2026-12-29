"""Bounded installation diagnostics shared by the CLI and live health."""

from pathlib import Path

from pydantic import BaseModel

from cortex.experience.update_review import UpdateDifference


class UpdateStatus(BaseModel):
    active: str | None
    available: str | None
    checked_out: str | None
    pending: str | None
    previous: str | None
    retry_at: float
    outcome: str
    paused: bool
    connecting: bool
    request_id: str | None = None
    request_digest: str | None = None
    update: UpdateDifference | None = None
    required_action: str | None = None

    @classmethod
    def capture(cls, home: Path) -> "UpdateStatus":
        from cortex.setup.updates.state import Installation

        state = Installation.read(home)
        review = state.review
        change = review.proposal.difference if review else None
        return cls(
            active=state.active.revision,
            available=state.available,
            checked_out=state.checked_out,
            pending=state.pending.revision if state.pending else None,
            previous=state.previous.revision if state.previous else None,
            retry_at=state.retry_at,
            outcome=state.outcome,
            paused=(home / "paused").exists(),
            connecting=state.trying,
            request_id=review.request_id if review else None,
            request_digest=review.request_digest if review else None,
            update=change,
            required_action=change.required_action if change else None,
        )
