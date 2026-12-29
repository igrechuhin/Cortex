"""Immutable identity for this process, independent of later promotions."""

from pathlib import Path

from .state import Release

current: tuple[Path, Release] | None = None
