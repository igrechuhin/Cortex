"""Typed state for recoverable multi-file plan completion."""

from __future__ import annotations

from enum import Enum
from pathlib import Path

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    field_validator,
    model_validator,
)

from cortex.core.plan_archive_category import ReversibleArchiveCategory
from cortex.core.pydantic_extra import EXTRA_FORBID


class CompletionPhase(str, Enum):
    """Persisted completion transaction phase."""

    PREPARED = "prepared"
    PLAN_WRITTEN = "plan_written"
    ROADMAP_WRITTEN = "roadmap_written"
    ARCHIVE_HISTORY_WRITTEN = "archive_history_written"
    ACTIVE_WRITTEN = "active_written"
    PROGRESS_WRITTEN = "progress_written"
    ARCHIVED = "archived"
    COMPLETED = "completed"
    ROLLED_BACK = "rolled_back"
    RECOVERY_REQUIRED = "recovery_required"


class CompletionFileKey(str, Enum):
    """Files owned by one completion transaction."""

    PLAN = "plan"
    ROADMAP = "roadmap"
    ARCHIVE_HISTORY = "archive_history"
    ACTIVE_CONTEXT = "active_context"
    PROGRESS = "progress"
    REFERENCE = "reference"


class CompletionRequest(BaseModel):
    """Normalized caller request used for retry identity."""

    model_config = ConfigDict(extra=EXTRA_FORBID)

    plan_title: str
    summary: str
    completion_date: str
    progress_entry: str | None
    plan_file_name: str | None


class CancellationInput(BaseModel):
    """Explicit operator intent and raw-byte guard supplied to archive_cancelled."""

    model_config = ConfigDict(extra=EXTRA_FORBID, strict=True)

    expected_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason: str = Field(min_length=1, max_length=1000)
    dry_run: StrictBool

    @field_validator("reason")
    @classmethod
    def validated_reason(cls, value: str) -> str:
        """Keep the request reason meaningful and suitable for a receipt."""
        stripped = value.strip()
        if not stripped:
            raise ValueError("Cancellation reason must be nonempty")
        return stripped


class CancellationRequest(BaseModel):
    """Persisted identity of an approved cancellation, independent of preview."""

    model_config = ConfigDict(extra=EXTRA_FORBID)

    plan_file_name: str
    expected_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    reason: str = Field(min_length=1, max_length=1000)


class ReversibleArchiveAction(str, Enum):
    """Operator-approved direction of the plan move."""

    ARCHIVE = "archive"
    RESTORE = "restore"


class ReversibleArchiveRequest(BaseModel):
    """Exact host-approved plan and roadmap inputs for one reversible move."""

    model_config = ConfigDict(extra=EXTRA_FORBID)

    plan_file_name: str
    action: ReversibleArchiveAction
    category: ReversibleArchiveCategory
    approval_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    expected_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_roadmap_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_history_sha256: str | None = Field(pattern=r"^[0-9a-f]{64}$")
    reason: str = Field(min_length=1, max_length=1000)


class CompletedArchiveRequest(BaseModel):
    """Archive an already completed plan without appending completion entries."""

    model_config = ConfigDict(extra=EXTRA_FORBID)

    plan_file_name: str
    has_roadmap: bool


PlanArchiveRequest = (
    CompletionRequest
    | CancellationRequest
    | ReversibleArchiveRequest
    | CompletedArchiveRequest
)


def uses_exact_transaction_bytes(request: PlanArchiveRequest) -> bool:
    """Use exact reads and exclusive moves for digest-bound operations."""
    return not isinstance(request, CompletionRequest)


class CompletionFileRecord(BaseModel):
    """Hashes and payload references for one transaction-owned file."""

    model_config = ConfigDict(extra=EXTRA_FORBID)

    key: CompletionFileKey
    relative_path: str
    before_exists: bool
    before_hash: str
    after_hash: str
    before_payload: str
    after_payload: str

    def written_phase(self) -> CompletionPhase:
        """Identify individual checkpoints for the lifecycle documents."""
        return {
            CompletionFileKey.PLAN: CompletionPhase.PLAN_WRITTEN,
            CompletionFileKey.ROADMAP: CompletionPhase.ROADMAP_WRITTEN,
            CompletionFileKey.ARCHIVE_HISTORY: CompletionPhase.ARCHIVE_HISTORY_WRITTEN,
            CompletionFileKey.ACTIVE_CONTEXT: CompletionPhase.ACTIVE_WRITTEN,
            CompletionFileKey.PROGRESS: CompletionPhase.PROGRESS_WRITTEN,
        }[self.key]


class PreparedCompletionFile(BaseModel):
    """Fully read before/after content held in memory before persistence."""

    model_config = ConfigDict(extra=EXTRA_FORBID)

    key: CompletionFileKey
    path: Path
    before: str
    after: str
    before_exists: bool = True


class PreparedPlanArchive(BaseModel):
    """Plan and optional roadmap edits shared by preview and apply."""

    source: Path
    destination: Path
    files: list[PreparedCompletionFile]
    roadmap_line_removed: int | None


class CompletionOperationRecord(BaseModel):
    """Bounded persisted record for retry and restart recovery."""

    model_config = ConfigDict(extra=EXTRA_FORBID, validate_assignment=True)

    schema_version: int = Field(default=1, ge=1, le=1)
    operation_id: str
    request_fingerprint: str
    request: PlanArchiveRequest
    phase: CompletionPhase
    files: list[CompletionFileRecord] = Field(max_length=4096)
    archive_source: str | None = None
    archive_destination: str | None = None
    roadmap_line_removed: int | None = Field(default=None, ge=1)
    active_context_line_inserted: int | None = Field(default=None, ge=1)
    progress_line_inserted: int | None = Field(default=None, ge=1)
    created_at: str
    updated_at: str
    error: str | None = None

    @model_validator(mode="after")
    def validate_archive_shape(self) -> "CompletionOperationRecord":
        """Reject malformed/tampered archive records before filesystem use."""
        keys = [
            item.key for item in self.files if item.key != CompletionFileKey.REFERENCE
        ]
        if len(keys) != len(set(keys)):
            raise ValueError("Completion operation contains duplicate file keys")
        has_source = self.archive_source is not None
        has_destination = self.archive_destination is not None
        if has_source != has_destination:
            raise ValueError("Completion archive paths must be present together")
        if has_source and CompletionFileKey.PLAN not in keys:
            raise ValueError("Completion archive record is missing plan state")
        if uses_exact_transaction_bytes(self.request) and not has_source:
            raise ValueError("Digest-bound record is missing archive paths")
        return self


def verify_archive_record_preimage(
    request: ReversibleArchiveRequest, item: CompletionFileRecord
) -> None:
    """Bind rollback payloads to the preimages covered by operator approval."""
    expected = {
        CompletionFileKey.PLAN: request.expected_sha256,
        CompletionFileKey.ROADMAP: request.expected_roadmap_sha256,
        CompletionFileKey.ARCHIVE_HISTORY: request.expected_history_sha256,
    }[item.key]
    if item.before_exists != (expected is not None):
        raise ValueError("Archive record preimage existence contradicts approved input")
    if expected is not None and item.before_hash != f"sha256:{expected}":
        raise ValueError("Archive record preimage digest contradicts approved input")
