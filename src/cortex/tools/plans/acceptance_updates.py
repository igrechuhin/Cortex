"""Exact-version acceptance edits through the existing plan enrich entrypoint."""

import json
from pathlib import Path

from pydantic import Field

from cortex.core.context_logging import MCPContext
from cortex.core.exceptions import FileLockTimeoutError
from cortex.core.file_system import FileSystemManager
from cortex.core.models import PlanStatus
from cortex.core.plan_acceptance import (
    acceptance_error,
    acceptance_rows,
    add_acceptance_definitions,
    uses_plan_acceptance,
)
from cortex.core.plan_metadata import read_plan_status_metadata
from cortex.core.usage_context import get_or_resolve_project_root
from cortex.tools.files.document_patch_operations import write_existing_document
from cortex.tools.files.guarded_mutation_evidence import GuardedMutationEvidence
from cortex.tools.files.guarded_operation_outcome import GuardedOperationOutcome
from cortex.tools.files.guarded_operation_refusal import GuardedOperationRefusal
from cortex.tools.models_base import StrictBaseModel
from cortex.tools.plans.active_plan_target import require_active_plan_target


class CriterionResultUpdate(StrictBaseModel):
    """One observed result with a stable criterion identity."""

    criterion_id: str = Field(pattern=r"^[a-z][a-z0-9-]*$")
    outcome: str = Field(pattern=r"^(pass|fail)$")
    actual: str = Field(min_length=1)
    evidence: str = Field(min_length=1)

    def suffix(self) -> str:
        """Render the result fields without allowing new Markdown rows."""
        fields = (self.outcome, self.actual.strip(), self.evidence.strip())
        if any(len(value.splitlines()) != 1 or " | " in value for value in fields):
            raise ValueError("Criterion result fields must be single-line values")
        return " | ".join(fields)


class AcceptanceUpdate(StrictBaseModel):
    """A compare-and-swap result update or a reasoned criteria addition."""

    expected_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    criteria: list[str] = Field(default_factory=list)
    reason: str | None = None
    replace_draft: bool = False
    results: list[CriterionResultUpdate] = Field(
        default_factory=lambda: list[CriterionResultUpdate]()
    )


def _updated_results(content: str, results: list[CriterionResultUpdate]) -> str:
    if error := acceptance_error(content):
        raise ValueError(error)
    updates = {result.criterion_id: result.suffix() for result in results}
    if len(updates) != len(results):
        raise ValueError("One result per acceptance criterion is allowed")
    lines = content.splitlines(keepends=True)
    for index, criterion in acceptance_rows(content):
        suffix = updates.pop(criterion.criterion_id, None)
        if suffix is None:
            continue
        line = lines[index].rstrip("\r\n")
        definition = " | ".join(line.split(" | ")[:4])
        ending = lines[index][len(line) :]
        lines[index] = f"{definition.rstrip()} | {suffix}{ending}"
    if updates:
        unknown = ", ".join(sorted(updates))
        raise ValueError(f"Unknown acceptance criteria: {unknown}")
    return "".join(lines)


def _updated_acceptance(content: str, request: AcceptanceUpdate) -> str:
    metadata = read_plan_status_metadata(content)
    if not uses_plan_acceptance(content) or not metadata.recognized:
        raise ValueError("Acceptance edits require a versioned plan and valid status")
    if metadata.status in {PlanStatus.DONE, PlanStatus.CANCELLED}:
        raise ValueError("Terminal plans cannot receive acceptance edits")
    if request.criteria and not request.results:
        return add_acceptance_definitions(
            content,
            request.criteria,
            request.reason or "",
            replace_draft=request.replace_draft,
        )
    if request.results and not request.criteria and not request.replace_draft:
        return _updated_results(content, request.results)
    raise ValueError("Provide either criteria with a reason or criterion results")


async def _apply_acceptance_update(
    root: Path,
    slug: str | None,
    request: AcceptanceUpdate,
    evidence: GuardedMutationEvidence,
) -> None:
    target = require_active_plan_target(root, slug)
    lock = target.with_suffix(".md.lock")
    manager = FileSystemManager(root)
    await manager.acquire_lock(lock)
    try:
        target = require_active_plan_target(root, slug)
        before = evidence.observe(root, target)
        if evidence.before_sha256 != request.expected_sha256:
            raise GuardedOperationRefusal(
                "Stale expected_sha256: plan bytes changed; read again",
                GuardedOperationOutcome.STALE_BASE,
            )
        after = _updated_acceptance(before.decode(), request).encode()
        if before != after:
            relative = target.relative_to(root).as_posix()
            write_existing_document(root, relative, target, before, after, evidence)
    finally:
        await manager.release_lock(lock)


async def update_plan_acceptance(
    slug: str | None, content: str, ctx: MCPContext | None
) -> str:
    """Record prospective criteria or retry evidence without changing plan ownership."""
    root = Path(await get_or_resolve_project_root(ctx))
    evidence = GuardedMutationEvidence()
    try:
        request = AcceptanceUpdate.model_validate_json(content)
        if root.absolute() != root.resolve():
            raise ValueError("Plan project root cannot traverse symlinks")
        await _apply_acceptance_update(root.absolute(), slug, request, evidence)
    except (OSError, ValueError, FileLockTimeoutError) as exc:
        return json.dumps(evidence.error_fields(exc))
    result = evidence.model_dump()
    result["status"] = "success"
    if evidence.after_sha256 is None:
        result["after_sha256"] = evidence.before_sha256
    return json.dumps(result)
