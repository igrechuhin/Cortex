"""Bounded host evidence for files a workflow actually consumed."""

from __future__ import annotations

import hashlib
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from cortex.core.workflow_entries import workflow_package_root

_MAX_BYTES = 4 * 1024 * 1024
_MAX_INPUTS = 128
_MAX_DEPTH = 8


class DependencyOrigin(StrEnum):
    PROJECT = "project"
    PACKAGE = "package"
    ARTIFACT = "artifact"


class WorkflowDependency(BaseModel):
    """Host load tree. Each node represents a read, never a request to execute."""

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)
    origin: DependencyOrigin
    path: str = Field(min_length=1, max_length=1024)
    digest: str | None = Field(default=None, pattern="^[0-9a-f]{64}$")
    children: list[WorkflowDependency] = Field(
        default_factory=list["WorkflowDependency"], max_length=_MAX_INPUTS
    )


class SourceIdentity(BaseModel):
    location: str
    target: str
    digest: str
    origin: DependencyOrigin | None = None


def source_identity(
    path: Path, boundary: Path, origin: DependencyOrigin = DependencyOrigin.PROJECT
) -> SourceIdentity:
    target = path.resolve(strict=True)
    if not target.is_relative_to(boundary.resolve(strict=True)) or not target.is_file():
        raise ValueError("Workflow source outside its allowed directory")
    with target.open("rb") as stream:
        body = stream.read(_MAX_BYTES + 1)
    if len(body) > _MAX_BYTES:
        raise ValueError("Workflow source too large")
    return SourceIdentity(
        location=str(path.absolute()),
        target=str(target),
        digest=hashlib.sha256(body).hexdigest(),
        origin=origin,
    )


def _dependency_root(
    root: Path, directory: Path | None, origin: DependencyOrigin
) -> Path:
    if origin is DependencyOrigin.PROJECT:
        return root
    if origin is DependencyOrigin.PACKAGE:
        package = workflow_package_root()
        if package is None:
            raise ValueError("Workflow package unavailable")
        return package
    if (
        directory is None
        or not directory.is_relative_to(root)
        or directory.resolve() != root.resolve() / directory.relative_to(root)
    ):
        raise ValueError("Run artifacts require a current workflow directory")
    artifacts = directory / "artifacts"
    if artifacts.is_symlink():
        raise ValueError("Linked workflow artifact directory")
    return artifacts


def _loaded_source(
    root: Path, directory: Path | None, dependency: WorkflowDependency
) -> SourceIdentity:
    path = Path(dependency.path)
    if path.is_absolute() or ".." in path.parts or str(path) != dependency.path:
        raise ValueError("Expected a canonical relative workflow dependency")
    boundary = _dependency_root(root, directory, dependency.origin)
    observed = source_identity(boundary / path, boundary, dependency.origin)
    if dependency.digest and dependency.digest != observed.digest:
        raise ValueError("Loaded workflow source digest changed")
    # AI: Never re-open a saved absolute target as evidence of its own origin.
    observed.location = dependency.path
    return observed


def collect_dependencies(
    root: Path,
    dependencies: list[WorkflowDependency],
    directory: Path | None = None,
    previous: list[SourceIdentity] | None = None,
) -> list[SourceIdentity]:
    """Deduplicate by scope and logical path, retaining distinct symlink aliases."""
    sources = {(item.origin, item.location): item for item in previous or []}
    pending: list[
        tuple[WorkflowDependency, frozenset[tuple[DependencyOrigin, str]]]
    ] = [(item, frozenset()) for item in dependencies]
    count = 0
    while pending:
        dependency, ancestors = pending.pop()
        count += 1
        if count > _MAX_INPUTS or len(ancestors) >= _MAX_DEPTH:
            raise ValueError("Workflow dependency tree too large or deep")
        key = (dependency.origin, dependency.path)
        if key in ancestors:
            raise ValueError("Cyclic workflow dependency")
        observed = _loaded_source(root, directory, dependency)
        if sources.setdefault(key, observed) != observed:
            raise ValueError("Conflicting workflow dependency")
        if len(sources) > _MAX_INPUTS:
            raise ValueError("Too many workflow dependencies")
        pending.extend((child, ancestors | {key}) for child in dependency.children)
    return list(sources.values())


def check_dependencies(
    root: Path, directory: Path | None, sources: list[SourceIdentity] | None
) -> None:
    if sources is None:
        raise ValueError("Legacy workflow lacks loaded dependency evidence")
    for saved in sources:
        if saved.origin is None:
            raise ValueError("Unknown workflow dependency origin")
        dependency = WorkflowDependency(origin=saved.origin, path=saved.location)
        current = _loaded_source(root, directory, dependency)
        if current.target != saved.target:
            raise ValueError("Workflow dependency target changed or missing")
        if current.digest != saved.digest:
            raise ValueError("Workflow source digest changed")
