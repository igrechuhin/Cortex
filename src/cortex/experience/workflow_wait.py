"""A decision is a checkpoint after published work, never a new attempt."""

from enum import StrEnum

from pydantic import AwareDatetime, BaseModel, ConfigDict

from cortex.core.phase_outcomes import PhaseStatus
from cortex.experience.decision_authority import DecisionDigest, DecisionId
from cortex.experience.decision_evidence import DecisionSubject, ReviewInputs
from cortex.experience.workflow_identity import digest


class WaitAction(StrEnum):
    WAIT = "wait"
    CONTINUE = "continue"
    REPLACE = "replace"
    RESUBMIT = "resubmit"


class WaitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    command: WaitAction
    run_id: DecisionId
    action: str
    scope: str
    inputs: ReviewInputs
    approve_phase: str
    revision_phase: str
    parent_run_id: DecisionId | None = None
    parent_phase: str | None = None


class GateTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    run_id: DecisionId
    step_id: DecisionDigest
    attempt_id: DecisionId
    identity: DecisionDigest
    approve_phase: str
    revision_phase: str | None = None


class GateRoute(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    child: GateTarget
    parent: GateTarget | None = None

    def binding(self) -> str:
        return digest(self.model_dump(mode="json"))


class WorkflowGate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    route: GateRoute
    subject: DecisionSubject
    request_id: DecisionId
    request_digest: DecisionDigest
    round: int
    started: AwareDatetime
    ended: AwareDatetime | None = None
    state: PhaseStatus = PhaseStatus.WAITING
    receipt: DecisionId | None = None
    next_phase: str | None = None
    published: bool = False

    def projection(self) -> dict[str, object]:
        return self.model_dump(
            mode="json",
            include={
                "request_id",
                "request_digest",
                "round",
                "state",
                "next_phase",
                "started",
                "ended",
                "published",
            },
        )
