"""Only the protected host attests who answered, what they saw and their verdict."""

from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Annotated

from fastmcp.server.dependencies import get_access_token
from mcp.server.auth.provider import principal_components
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, SecretStr, TypeAdapter

from cortex.core.operator_plan_holds import read_administrator_policy
from cortex.experience.workflow_identity import digest

_POLICY = Path("/etc/cortex-operator-decisions.json")
DecisionId = Annotated[str, Field(pattern="^[0-9a-f]{32}$")]
DecisionDigest = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]
Principal = Annotated[str, Field(min_length=1, max_length=256, pattern=r"^\S+$")]


class ResponderKind(StrEnum):
    OPERATOR = "operator"
    SYSTEM = "system"


class Verdict(StrEnum):
    APPROVE = "approve"
    REVISE = "revise"
    REJECT = "reject"


class Answer(BaseModel):
    """Immutable, restricted audit evidence. Never expose identities publicly."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    responder: Principal
    kind: ResponderKind
    verdict: Verdict
    attestation_digest: DecisionDigest


class _Attestation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    project_root: str
    request_id: DecisionId
    request_digest: DecisionDigest
    responder: Principal
    kind: ResponderKind
    verdict: Verdict
    expires_at: AwareDatetime
    feedback_reader: tuple[Principal, Principal, Principal] | None = None
    feedback: SecretStr | None = Field(default=None, max_length=8192)

    def evidence(self) -> Answer:
        # AI: Bind private feedback without copying it into the workflow database.
        fields = self.model_dump(mode="json", exclude={"feedback"})
        comment = self.feedback.get_secret_value() if self.feedback else None
        return Answer(
            responder=self.responder,
            kind=self.kind,
            verdict=self.verdict,
            attestation_digest=digest([fields, comment]),
        )


_ATTESTATIONS = TypeAdapter(list[_Attestation])


def decision_time() -> datetime:
    return datetime.now(UTC)


def _trusted_row(root: Path, request_id: str, request_digest: str) -> _Attestation:
    try:
        rows = _ATTESTATIONS.validate_json(read_administrator_policy(_POLICY))
    except (OSError, ValueError) as exc:
        raise PermissionError("Unverified operator decision") from exc
    matches = [row for row in rows if row.request_id == request_id]
    if (
        len(matches) != 1
        or matches[0].project_root != str(root.resolve())
        or matches[0].request_digest != request_digest
        or matches[0].expires_at <= decision_time()
    ):
        raise PermissionError("No unique current operator decision")
    return matches[0]


def verified_answer(root: Path, request_id: str, request_digest: str) -> Answer:
    """The caller can trigger import, but cannot choose the responder or answer."""
    return _trusted_row(root, request_id, request_digest).evidence()


def protected_feedback(
    root: Path,
    request_id: str,
    request_digest: str,
    answer: Answer,
    *,
    optional: bool = False,
) -> str:
    row = _trusted_row(root, request_id, request_digest)
    if optional and not row.feedback and row.evidence() == answer:
        return ""
    token = get_access_token()
    if (
        not token
        or not row.feedback_reader
        or principal_components(token) != row.feedback_reader
        or "cortex:decisions:feedback" not in token.scopes
        or (
            token.expires_at is not None
            and token.expires_at <= decision_time().timestamp()
        )
        or row.evidence() != answer
        or not row.feedback
    ):
        raise PermissionError("Private feedback unavailable")
    return row.feedback.get_secret_value()
