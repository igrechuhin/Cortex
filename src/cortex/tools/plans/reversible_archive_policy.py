"""Read exact plan lifecycle approvals from host administrator policy."""

from pathlib import Path

from pydantic import Field, TypeAdapter

from cortex.core.operator_plan_holds import read_administrator_policy
from cortex.tools.plans.completion_transaction_models import ReversibleArchiveRequest

_POLICY = Path("/etc/cortex-plan-archive-approvals.json")


class ArchiveApproval(ReversibleArchiveRequest):
    """One host-owned approval bound to a canonical Cortex project."""

    project_root: str = Field(min_length=1)


_APPROVALS = TypeAdapter(list[ArchiveApproval])


def read_archive_approvals() -> list[ArchiveApproval]:
    return _APPROVALS.validate_json(read_administrator_policy(_POLICY))


def verify_archive_approval(root: Path, request: ReversibleArchiveRequest) -> None:
    """Reject missing, conflicting or mismatched approvals before any write."""
    try:
        approvals = read_archive_approvals()
    except (OSError, ValueError) as exc:
        raise PermissionError(
            "No readable administrator plan archive approval policy"
        ) from exc
    candidates = [row for row in approvals if row.approval_id == request.approval_id]
    expected = ArchiveApproval(**request.model_dump(), project_root=str(root))
    if candidates != [expected]:
        raise PermissionError(
            "No exact administrator plan archive approval for this action"
        )
