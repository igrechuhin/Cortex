"""Reversible archive categories reserved for the authorized plan lifecycle."""

from enum import StrEnum
from pathlib import PurePath


class ReversibleArchiveCategory(StrEnum):
    """Named plan archive directories that leave prerequisites outstanding."""

    DEFERRED = "Deferred"
    REFERENCE = "Reference"


def reversible_archive_category(path: str) -> ReversibleArchiveCategory | None:
    """Recognize a protected category from a plans-root-relative path."""
    parts = PurePath(path).parts
    if len(parts) < 3 or parts[0] != "archive":
        return None
    return next(
        (category for category in ReversibleArchiveCategory if category == parts[1]),
        None,
    )
