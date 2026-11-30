"""Canonical path and input validation for reversible plan archives."""

import re
from pathlib import Path

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.plan_archive_category import ReversibleArchiveCategory
from cortex.tools.plans.completion_transaction_models import ReversibleArchiveAction

_SLUG = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._-]*")


def archive_plan_filename(slug: str | None) -> str:
    """Validate one bare plan identity, excluding separators and extensions."""
    if (
        slug is None
        or not _SLUG.fullmatch(slug)
        or ".." in slug
        or slug.lower().endswith(".md")
    ):
        raise ValueError("An exact root active plan slug without .md is required")
    return f"{slug}.md"


def reversible_archive_paths(
    root: Path, name: str, category: ReversibleArchiveCategory
) -> tuple[Path, Path, Path]:
    """Return active document, archived document and durable history paths."""
    if not name.endswith(".md") or name != archive_plan_filename(name[:-3]):
        raise ValueError("Reversible archive requires a canonical plan filename")
    plans = get_cortex_path(root, CortexResourceType.PLANS)
    archive = get_cortex_path(root, CortexResourceType.PLANS_ARCHIVE)
    archived = archive / category.value / name
    # AI: Keep history keyed by plan identity across categories and repeated cycles.
    history = archive / ".lifecycle" / f"{name}.json"
    return plans / name, archived, history


def reversible_move_paths(
    root: Path,
    name: str,
    category: ReversibleArchiveCategory,
    action: ReversibleArchiveAction,
) -> tuple[Path, Path]:
    """Return canonical source and destination in the requested direction."""
    active, archived, _ = reversible_archive_paths(root, name, category)
    if action == ReversibleArchiveAction.ARCHIVE:
        return active, archived
    return archived, active
