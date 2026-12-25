"""Prepare and verify path-only link changes belonging to a plan move."""

from pathlib import Path
from urllib.parse import unquote_to_bytes

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.plan_acceptance import (
    acceptance_criteria,
    acceptance_definitions_digest,
    acceptance_error,
    uses_plan_acceptance,
)
from cortex.core.plan_metadata import first_frontmatter_block
from cortex.tools.files.artifact_migration_inventory import (
    editable_reference,
    reference_files,
)
from cortex.tools.files.artifact_migration_links import rewrite_links
from cortex.tools.plans.completion_transaction_io import validate_contained_path
from cortex.tools.plans.completion_transaction_models import (
    CompletionFileKey,
    PreparedCompletionFile,
)


def preserve_verified_definitions(before: str, linked: str) -> str:
    """Keep verified acceptance definitions valid after a link-only rewrite."""
    # AI: Only a verified seal may follow a deterministic path replacement in a
    # definition. Never seal pending criteria or legitimize unrelated edits.
    if not uses_plan_acceptance(before) or acceptance_error(before) is not None:
        return linked
    original = acceptance_definitions_digest(acceptance_criteria(before))
    relocated = acceptance_definitions_digest(acceptance_criteria(linked))
    if original == relocated:
        return linked
    header = first_frontmatter_block(linked)
    if header is None or header.count(original) != 1:
        raise ValueError("Cannot identify a unique acceptance baseline for relocation")
    updated = linked.replace(original, relocated, 1)
    if error := acceptance_error(updated):
        raise ValueError(error)
    return updated


def relocated_markdown(
    root: Path, path: Path, text: str, source: Path, destination: Path
) -> str:
    """Resolve from the original directory and render from the final directory."""
    final = destination if path == source else path
    linked = rewrite_links(
        text.encode(), path, final, {source: destination}, root
    ).decode()
    if linked == text or not path.is_relative_to(
        get_cortex_path(root, CortexResourceType.PLANS)
    ):
        return linked
    return preserve_verified_definitions(text, linked)


def _mentions_filename(data: bytes, name: bytes) -> bool:
    # AI: Skip parsing large documents that mention neither the literal name
    # nor its Markdown-escaped or percent-encoded form.
    if name in data:
        return True
    if b"%" not in data and b"\\" not in data:
        return False
    return name in unquote_to_bytes(data.replace(b"\\", b""))


def prepare_references(
    root: Path, source: Path, destination: Path, files: list[PreparedCompletionFile]
) -> None:
    """Merge incoming links into prepared documents and capture other edits once."""
    owned = {item.path for item in files}
    for item in files:
        if item.key in {
            CompletionFileKey.ROADMAP,
            CompletionFileKey.ACTIVE_CONTEXT,
            CompletionFileKey.PROGRESS,
        }:
            item.after = relocated_markdown(
                root, item.path, item.after, source, destination
            )
    for path in reference_files(root):
        if path in owned or not editable_reference(root, path):
            continue
        data = path.read_bytes()
        if not _mentions_filename(data, source.name.encode()):
            continue
        before = data.decode()
        after = relocated_markdown(root, path, before, source, destination)
        if before != after:
            files.append(
                PreparedCompletionFile(
                    key=CompletionFileKey.REFERENCE,
                    path=path,
                    before=before,
                    after=after,
                )
            )


def preview_references(
    root: Path, source: Path, destination: Path, files: list[PreparedCompletionFile]
) -> list[str]:
    """Show exactly which additional documents need link updates without writing."""
    prepare_references(root, source, destination, files)
    return [
        item.path.relative_to(root).as_posix()
        for item in files
        if item.key == CompletionFileKey.REFERENCE
    ]


def validate_reference_path(root: Path, relative: str) -> Path:
    """Recheck persisted reference names before recovery or replacement."""
    path = root / relative
    if (
        not editable_reference(root, path)
        or path.relative_to(root).as_posix() != relative
    ):
        raise ValueError("Invalid plan archive reference target")
    validate_contained_path(path, root)
    return path
