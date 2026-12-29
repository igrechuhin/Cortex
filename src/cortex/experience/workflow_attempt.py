"""Transition evidence. One logical step may have several independent attempts."""

from __future__ import annotations

import os
import platform
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from cortex.core.phase_outcomes import PhaseStatus
from cortex.experience.models import new_experience_id
from cortex.experience.workflow_identity import digest


class AttemptState(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    INTERRUPTED = "interrupted"
    COMPLETED = "completed"
    FAILED = "failed"
    WAITING = PhaseStatus.WAITING
    REVISION = PhaseStatus.REVISION
    REJECTED = PhaseStatus.REJECTED


class Worker(BaseModel):
    """Worker and a single, initially absent local output, if declared."""

    model_config = ConfigDict(extra="forbid", strict=True)
    worker_pid: int = Field(default_factory=os.getpid, gt=0, le=2**31 - 1)
    create_path: str | None = Field(default=None, min_length=1, max_length=1024)

    def verify_output(self, root: Path) -> None:
        if not self.create_path:
            raise ValueError("Unresolved effect. Reconcile before retry")
        path = root / self.create_path
        if (
            not Path(self.create_path).is_absolute()
            and path.parent.resolve(strict=True) == path.parent
            and path.is_relative_to(root)
        ):
            try:
                _ = path.lstat()
            except FileNotFoundError:
                return
        raise ValueError("Effect already present or output path unsafe")


def worker_alive(pid: int, host: str) -> bool:
    if platform.node() != host:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


class ObservationReason(StrEnum):
    REUSED = "reused verification"
    INVALIDATED = "invalidated evidence"
    RETRY = "retry after failure"
    RESTARTED = "repeat after unfinished attempt"
    REPEATED = "repeat after completion"
    CONTINUATION = "partial work"
    GAPS = "review found gaps"


def _reason(
    payload: dict[str, object], previous: Transition | None
) -> ObservationReason | None:
    if payload.get("reused_ordered_verification") is True or isinstance(
        payload.get("reused_test_evidence"), dict
    ):
        return ObservationReason.REUSED
    if payload.get("invalidated") is True:
        return ObservationReason.INVALIDATED
    if payload.get("review_outcome") == "gaps_found":
        return ObservationReason.GAPS
    if payload.get("step_fully_complete") is False:
        return ObservationReason.CONTINUATION
    if previous is None:
        return None
    if previous.status == PhaseStatus.FAILED:
        return ObservationReason.RETRY
    if previous.status == PhaseStatus.RUNNING:
        return ObservationReason.RESTARTED
    return ObservationReason.REPEATED


class Transition(BaseModel):
    """Link the persisted branch decision to one exact store node and publication."""

    node_id: str
    phase: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    status: PhaseStatus
    step_id: str
    attempt_id: str
    ordinal: int = Field(ge=1)
    retry_remaining: int = Field(ge=0)
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    worker: Worker
    host: str = Field(default_factory=platform.node)
    decision: str
    evidence: str
    reason: ObservationReason | None = None

    def state(self) -> AttemptState:
        if self.status == PhaseStatus.RUNNING and not worker_alive(
            self.worker.worker_pid, self.host
        ):
            return AttemptState.INTERRUPTED
        return AttemptState(self.status.value)


def decision(payload: dict[str, object]) -> str:
    # AI: retain only bounded control-flow values, never an arbitrary result body.
    review = payload.get("review_outcome")
    if review in ("no_gaps", "gaps_found"):
        return str(review)
    complete = payload.get("step_fully_complete")
    if isinstance(complete, bool):
        return "review" if complete else "continue"
    return str(payload["phase_status"])


def _latest(history: list[Transition], phase: str) -> Transition | None:
    return next((event for event in reversed(history) if event.phase == phase), None)


def transition(
    run_id: str,
    history: list[Transition],
    retries: int,
    node_id: str,
    payload: dict[str, object],
    worker: Worker | None,
) -> Transition:
    phase = str(payload["phase"])
    previous = _latest(history, phase)
    # AI: publishing a running worker's result closes that attempt. Only an
    # explicit new dispatch consumes a retry while a phase is already running.
    if previous and previous.status == PhaseStatus.RUNNING and worker is None:
        reason = _reason(payload, None) or previous.reason
        ordinal, attempt = previous.ordinal, previous.attempt_id
        worker = previous.worker
    else:
        reason = _reason(payload, previous)
        ordinal = previous.ordinal + 1 if previous else 1
        attempt = new_experience_id()
    return Transition(
        node_id=node_id,
        phase=phase,
        status=PhaseStatus(payload["phase_status"]),
        step_id=digest([run_id, phase]),
        attempt_id=attempt,
        ordinal=ordinal,
        retry_remaining=max(0, retries + 1 - ordinal),
        worker=worker or Worker(),
        decision=decision(payload),
        evidence=digest(payload),
        reason=reason,
    )
