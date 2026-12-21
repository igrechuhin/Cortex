"""Recover a missing v1 seal only for a pristine, Git-pinned plan."""

import asyncio
import hashlib
import json
import re
import subprocess
from pathlib import Path

from pydantic import Field, StrictBool

from cortex.core.context_logging import MCPContext
from cortex.core.exceptions import FileLockTimeoutError
from cortex.core.file_system import FileSystemManager
from cortex.core.plan_acceptance import (
    acceptance_error,
    acceptance_rows,
    seal_new_acceptance_definitions,
)
from cortex.core.plan_metadata import first_frontmatter_block, read_frontmatter_fields
from cortex.core.usage_context import get_or_resolve_project_root
from cortex.tools.files.document_patch_operations import write_existing_document
from cortex.tools.files.guarded_mutation_evidence import GuardedMutationEvidence
from cortex.tools.files.guarded_operation_outcome import GuardedOperationOutcome
from cortex.tools.files.guarded_operation_refusal import (
    GuardedOperationRefusal,
    validate_guarded_path,
)
from cortex.tools.models_base import StrictBaseModel
from cortex.tools.plans.active_plan_target import require_active_plan_target


class BaselineRepair(StrictBaseModel):
    """Bind the request to both the current bytes and the introducing revision."""

    expected_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    original_commit: str = Field(pattern=r"^[0-9a-f]{40}([0-9a-f]{24})?$")
    reason: str = Field(pattern=r"\S")
    dry_run: StrictBool


def _git(root: Path, *args: str) -> bytes:
    # Read binary blobs verbatim, including CRLF. Never consult replacement objects.
    result = subprocess.run(
        ["git", "--no-replace-objects", *args],
        cwd=root,
        capture_output=True,
        timeout=10,
        check=False,
    )
    if result.returncode:
        raise GuardedOperationRefusal("Cannot verify original plan in Git")
    return result.stdout


def _verify_history(
    root: Path, relative: str, before: bytes, original_commit: str
) -> None:
    info = _git(root, "rev-parse", "--show-toplevel", "--is-shallow-repository")
    if info.splitlines() != [bytes(root), b"false"]:
        raise GuardedOperationRefusal(
            "A complete repository at project root is required"
        )
    history = _git(
        root, "rev-list", "--full-history", "--max-count=2", "HEAD", "--", relative
    )
    if history.splitlines() != [original_commit.encode()]:
        raise GuardedOperationRefusal("Expected one original revision of the plan")
    for revision in (original_commit, "HEAD", ""):
        if _git(root, "cat-file", "blob", f"{revision}:{relative}") != before:
            raise GuardedOperationRefusal("Original, HEAD, index and plan must agree")


def _seal_missing(content: str) -> bytes:
    block = first_frontmatter_block(content)
    if not block or any(
        not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9-]*:.*", line)
        for line in block.splitlines()
    ):
        raise GuardedOperationRefusal("Expected simple explicit plan metadata")
    if (
        read_frontmatter_fields(content, "status") != ["PENDING"]
        or read_frontmatter_fields(content, "acceptance") != ["1"]
        or read_frontmatter_fields(content, "acceptance_baseline")
    ):
        raise GuardedOperationRefusal("Expected a pending v1 plan with no baseline")
    lines = content.splitlines(keepends=True)
    if any(len(lines[i].split(" | ")) != 4 for i, _ in acceptance_rows(content)):
        raise GuardedOperationRefusal("Cannot seal after results have been recorded")
    newline = "\r\n" if lines[0].endswith("\r\n") else "\n"
    lines.insert(len(block.splitlines()) + 1, "acceptance_baseline: pending" + newline)
    sealed = seal_new_acceptance_definitions("".join(lines))
    if error := acceptance_error(sealed):
        raise GuardedOperationRefusal(error)
    return sealed.encode()


async def _repair(
    root: Path,
    slug: str | None,
    request: BaselineRepair,
    evidence: GuardedMutationEvidence,
) -> str:
    lock = require_active_plan_target(root, slug).with_suffix(".md.lock")
    validate_guarded_path(lock, root)
    manager = FileSystemManager(root)
    await manager.acquire_lock(lock)
    try:
        target = require_active_plan_target(root, slug)
        relative = target.relative_to(root).as_posix()
        before = evidence.observe(root, target)
        if evidence.before_sha256 != request.expected_sha256:
            raise GuardedOperationRefusal(
                "Stale expected_sha256", GuardedOperationOutcome.STALE_BASE
            )
        after = _seal_missing(before.decode())
        await asyncio.to_thread(
            _verify_history, root, relative, before, request.original_commit
        )
        if not request.dry_run:
            write_existing_document(root, relative, target, before, after, evidence)
        return hashlib.sha256(after).hexdigest()
    finally:
        await manager.release_lock(lock)


async def repair_acceptance_baseline(
    slug: str | None, content: str | None, ctx: MCPContext | None
) -> str:
    """Seal only the intact original definitions, never supply a result or status."""
    root = Path(await get_or_resolve_project_root(ctx))
    evidence = GuardedMutationEvidence()
    try:
        if ".." in root.parts or root.absolute() != root.resolve():
            raise GuardedOperationRefusal("Plan project root cannot traverse symlinks")
        request = BaselineRepair.model_validate_json(content or "{}")
        digest = await _repair(root.absolute(), slug, request, evidence)
    except (
        OSError,
        ValueError,
        FileLockTimeoutError,
        subprocess.TimeoutExpired,
    ) as exc:
        return json.dumps(evidence.error_fields(exc))
    return json.dumps(
        {
            **evidence.model_dump(),
            "operation": "repair_acceptance_baseline",
            "status": "success",
            "original_commit": request.original_commit,
            "reason": request.reason,
            "dry_run": request.dry_run,
            "after_sha256": digest,
        }
    )
