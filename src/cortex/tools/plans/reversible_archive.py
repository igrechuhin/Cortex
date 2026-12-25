"""Public Plan archive and restore operations using protected approved requests."""

from pathlib import Path
from uuid import uuid4

from pydantic import Field, field_validator

from cortex.core.canonical_project import sha256_bytes
from cortex.core.context_logging import MCPContext
from cortex.core.models import OperationStatus, PlanStatus
from cortex.core.plan_archive_category import ReversibleArchiveCategory
from cortex.core.usage_context import get_or_resolve_project_root
from cortex.tools.models_base import StrictBaseModel
from cortex.tools.plans.archive_links import preview_references
from cortex.tools.plans.completion_transaction import run_completion_transaction
from cortex.tools.plans.completion_transaction_models import (
    ReversibleArchiveAction,
    ReversibleArchiveRequest,
)
from cortex.tools.plans.reversible_archive_paths import (
    archive_plan_filename,
    reversible_move_paths,
)
from cortex.tools.plans.reversible_archive_policy import (
    ArchiveApproval,
    verify_archive_approval,
)
from cortex.tools.plans.reversible_archive_prepare import (
    ArchivePreimages,
    prepare_reversible_archive,
    read_archive_preimages,
)


class ArchiveInput(StrictBaseModel):
    """Apply only an exact trusted approval; preview can discover current bytes."""

    category: ReversibleArchiveCategory
    reason: str = Field(min_length=1, max_length=1000)
    dry_run: bool = Field(strict=True)
    approval_id: str | None = Field(None, pattern=r"^[0-9a-f]{32}$")
    expected_sha256: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    expected_roadmap_sha256: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")
    expected_history_sha256: str | None = Field(None, pattern=r"^[0-9a-f]{64}$")

    @field_validator("reason")
    @classmethod
    def nonempty_reason(cls, value: str) -> str:
        """Normalize a meaningful operator reason."""
        reason = value.strip()
        if not reason:
            raise ValueError("An archive or restore reason is required")
        return reason


class ArchiveResult(StrictBaseModel):
    """Preview or durable outcome for a reversible lifecycle transition."""

    status: OperationStatus
    message: str
    action: ReversibleArchiveAction
    dry_run: bool | None = None
    category: ReversibleArchiveCategory | None = None
    approval: ArchiveApproval | None = None
    source: str | None = None
    destination: str | None = None
    projected_status: PlanStatus | None = None
    operation_id: str | None = None
    idempotent_replay: bool = False
    reference_updates: list[str] | None = None
    recovery_required: bool = False
    error: str | None = None


def _preview_request(
    paths: ArchivePreimages,
    name: str,
    action: ReversibleArchiveAction,
    inputs: ArchiveInput,
) -> ReversibleArchiveRequest:
    history_sha = (
        sha256_bytes(paths.history_path.read_bytes())
        if paths.history_path.exists()
        else None
    )
    return ReversibleArchiveRequest(
        plan_file_name=name,
        action=action,
        category=inputs.category,
        reason=inputs.reason,
        approval_id=inputs.approval_id or uuid4().hex,
        expected_history_sha256=inputs.expected_history_sha256 or history_sha,
        expected_sha256=inputs.expected_sha256 or sha256_bytes(paths.plan.encode()),
        expected_roadmap_sha256=inputs.expected_roadmap_sha256
        or sha256_bytes(paths.roadmap.encode()),
    )


def _preview(
    root: Path, name: str, action: ReversibleArchiveAction, inputs: ArchiveInput
) -> ArchiveResult:
    paths = read_archive_preimages(root, name, inputs.category, action)
    request = _preview_request(paths, name, action, inputs)
    prepared = prepare_reversible_archive(root, request)
    return ArchiveResult(
        status=OperationStatus.SUCCESS,
        message="Plan archive operation preview",
        action=action,
        category=inputs.category,
        dry_run=True,
        reference_updates=preview_references(
            root, paths.source, paths.destination, prepared.files
        ),
        approval=ArchiveApproval(**request.model_dump(), project_root=str(root)),
        source=paths.source.relative_to(root).as_posix(),
        destination=paths.destination.relative_to(root).as_posix(),
        projected_status=prepared.status,
    )


def _approved_request(
    name: str, action: ReversibleArchiveAction, inputs: ArchiveInput
) -> ReversibleArchiveRequest:
    if not (
        inputs.approval_id and inputs.expected_sha256 and inputs.expected_roadmap_sha256
    ):
        raise ValueError("Apply requires approval_id and both expected SHA-256 digests")
    return ReversibleArchiveRequest(
        plan_file_name=name,
        action=action,
        category=inputs.category,
        reason=inputs.reason,
        approval_id=inputs.approval_id,
        expected_sha256=inputs.expected_sha256,
        expected_roadmap_sha256=inputs.expected_roadmap_sha256,
        expected_history_sha256=inputs.expected_history_sha256,
    )


async def _apply(
    root: Path, name: str, action: ReversibleArchiveAction, inputs: ArchiveInput
) -> ArchiveResult:
    request = _approved_request(name, action, inputs)
    verify_archive_approval(root, request)
    source, destination = reversible_move_paths(root, name, inputs.category, action)
    result = await run_completion_transaction(root, request)
    return ArchiveResult(
        status=result.status,
        message=result.message,
        action=action,
        category=inputs.category,
        dry_run=False,
        error=result.error,
        source=source.relative_to(root).as_posix(),
        destination=destination.relative_to(root).as_posix(),
        operation_id=result.operation_id,
        idempotent_replay=result.idempotent_replay,
        recovery_required=result.recovery_required,
    )


async def move_reversible_plan(
    slug: str | None,
    content: str | None,
    ctx: MCPContext | None,
    action: ReversibleArchiveAction,
) -> str:
    """Preview or execute one explicitly approved plan lifecycle transition."""
    root = Path(await get_or_resolve_project_root(ctx)).absolute()
    try:
        if root != root.resolve():
            raise ValueError("Plan project root cannot traverse symlinks")
        parsed = ArchiveInput.model_validate_json(content or "{}")
        name = archive_plan_filename(slug)
        result = (
            _preview(root, name, action, parsed)
            if parsed.dry_run
            else await _apply(root, name, action, parsed)
        )
    except (OSError, ValueError) as exc:
        result = ArchiveResult(
            status=OperationStatus.ERROR,
            message="Plan archive operation rejected",
            action=action,
            error=str(exc),
        )
    return result.model_dump_json()
