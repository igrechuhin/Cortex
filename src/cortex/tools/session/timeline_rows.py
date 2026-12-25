"""Safe, bounded evidence for one observed attempt or tool call."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import AwareDatetime, BaseModel, Field, computed_field

from cortex.experience.workflow_activity import TOOLS, Outcome
from cortex.experience.workflow_attempt import AttemptState, Transition

from .phase_contracts import RESULT_MODELS
from .workflow_preview import Decision


class Timing(StrEnum):
    MEASURED = "measured"
    ACTIVE = "elapsed"
    UNKNOWN = "unknown"


class Interval(BaseModel):
    started: AwareDatetime | None = None
    ended: AwareDatetime | None = None
    timing: Timing = Timing.UNKNOWN
    seconds: float | None = None

    def measure(self, now: datetime | None = None) -> None:
        until = self.ended or now
        if self.started and until and until >= self.started:
            self.seconds = (until - self.started).total_seconds()
            self.timing = Timing.MEASURED if self.ended else Timing.ACTIVE

    def label(self) -> str:
        value = f" {self.seconds:.3f}s" if self.seconds is not None else ""
        at = self.started or self.ended
        return f"{at.isoformat() if at else 'unknown'} {self.timing}{value}"


class ToolRow(Interval):
    call_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    tool: str
    outcome: Outcome | None

    @computed_field
    @property
    def text(self) -> str:
        name = self.tool if self.tool in TOOLS else "custom"
        return f"{name} {self.call_id} {self.outcome or 'incomplete'} {self.label()}"


class AttemptRow(Interval):
    phase: str
    step_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    attempt_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    ordinal: int
    status: AttemptState
    observation: Decision
    tool_count: int = 0
    open_calls: int = 0

    @computed_field
    @property
    def text(self) -> str:
        observed = self.observation
        return (
            f"{self.phase} #{self.ordinal} {self.status} {self.label()} "
            + f"{observed.decision} ({observed.reason}) "
            + f"tools {self.tool_count}, incomplete {self.open_calls}"
        )


class Attempt(BaseModel):
    first: Transition
    last: Transition
    superseded: bool = False

    def state(self, closed: bool) -> AttemptState:
        if self.last.status == "running":
            if closed or self.superseded:
                return AttemptState.INTERRUPTED
            return self.last.state()
        return AttemptState(self.last.status.value)

    def project(self, pipeline: str, closed: bool, now: datetime) -> AttemptRow:
        event = self.last
        status = self.state(closed)
        row = AttemptRow(
            phase=(
                event.phase
                if event.phase in RESULT_MODELS.get(pipeline, {})
                else "custom"
            ),
            step_id=event.step_id,
            attempt_id=event.attempt_id,
            ordinal=event.ordinal,
            status=status,
            observation=_observation(event),
            started=self.first.observed_at if self.first.status == "running" else None,
            ended=(
                event.observed_at if event.status in ("completed", "failed") else None
            ),
        )
        row.measure(now if status is AttemptState.RUNNING else None)
        return row


def _observation(event: Transition) -> Decision:
    decision = event.decision
    if decision not in {
        "running",
        "completed",
        "failed",
        "review",
        "continue",
        "no_gaps",
        "gaps_found",
    }:
        decision = "unknown"
    return Decision(
        decision=decision,
        reason=event.reason.value if event.reason else "phase result",
        evidence=(
            event.evidence
            if len(event.evidence) == 64
            and all(c in "0123456789abcdef" for c in event.evidence)
            else "unavailable"
        ),
    )
