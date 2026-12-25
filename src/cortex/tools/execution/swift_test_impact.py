# cspell:words modulemap pbxproj xcconfig xcscheme xctestplan
"""Identify SwiftPM test targets affected by a staged change."""

from __future__ import annotations

import logging
import os
import subprocess
from collections import defaultdict
from enum import StrEnum
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

from pydantic import BaseModel, ConfigDict, Field

from cortex.tools.execution.pre_commit_final_tree import StagedCandidate

logger = logging.getLogger(__name__)

_COMPILED_SUFFIXES = frozenset(
    {
        ".swift",
        ".c",
        ".cc",
        ".cpp",
        ".cxx",
        ".h",
        ".hpp",
        ".m",
        ".mm",
        ".s",
        ".modulemap",
    }
)
_CONFIG_SUFFIXES = frozenset({".pbxproj", ".xcconfig", ".xcscheme", ".xctestplan"})
_CONFIG_DIRECTORIES = frozenset({".cortex", ".github", ".swiftpm"})
_FILE_MODES = frozenset({b"000000", b"100644", b"100755"})


class _Scope(StrEnum):
    FULL = "full"
    AFFECTED = "affected"


class SwiftTestImpact(BaseModel):
    """Staged SwiftPM impact and the production files requiring coverage."""

    scope: _Scope = _Scope.FULL
    reason: str
    proposed_test_targets: tuple[str, ...] = ()
    total_test_targets: int | None = None
    production_files: tuple[str, ...] = ()
    test_files: dict[str, str] = Field(default_factory=dict)
    test_only: bool = False

    def log_for(self, candidate: StagedCandidate | None) -> None:
        """Record the recommendation in the detached quality worker log."""
        if candidate is not None:
            logger.info(
                "Swift test impact for staged tree %s: %s",
                candidate.tree,
                self.model_dump_json(),
            )
        else:
            logger.info("Swift test impact before Commit: %s", self.model_dump_json())


class _TargetKind(StrEnum):
    REGULAR = "regular"
    EXECUTABLE = "executable"
    TEST = "test"
    MACRO = "macro"
    PLUGIN = "plugin"
    SYSTEM = "system"
    BINARY = "binary"


class _Resource(BaseModel):
    path: str


class _Target(BaseModel):
    name: str
    kind: _TargetKind = Field(alias="type")
    path: str | None = None
    sources: tuple[str, ...] | None = None
    exclude: tuple[str, ...]
    resources: tuple[_Resource, ...]
    dependencies: tuple[dict[str, tuple[object, ...]], ...]
    plugins: tuple[dict[str, tuple[object, ...]], ...] = Field(
        default=(), alias="pluginUsages"
    )
    public_headers_path: str | None = Field(default=None, alias="publicHeadersPath")

    def directory(self) -> PurePosixPath:
        """Apply the standard SwiftPM layout when no target path is declared."""
        if self.path is not None:
            return _relative(self.path)
        if self.kind is _TargetKind.TEST:
            return _relative(f"Tests/{self.name}")
        if self.kind is _TargetKind.PLUGIN:
            return _relative(f"Plugins/{self.name}")
        return _relative(f"Sources/{self.name}")

    def owns_input(self, path: PurePosixPath) -> bool:
        """Recognize compiled inputs and explicit resource files or directories."""
        if _within(path, self.exclude):
            return False
        if _within(path, tuple(resource.path for resource in self.resources)):
            return True
        if path.suffix.lower() not in _COMPILED_SUFFIXES:
            return False
        if self.sources is None or _within(path, self.sources):
            return True
        headers = self.public_headers_path or "include"
        return path.suffix.lower() in {".h", ".hpp"} and _within(path, (headers,))


class _SourceControlLocation(BaseModel):
    remote: tuple[dict[str, str], ...] = Field(min_length=1)


class _ExternalPackage(BaseModel):
    identity: str
    location: _SourceControlLocation


class _PackageDependency(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_control: tuple[_ExternalPackage, ...] = Field(
        alias="sourceControl", min_length=1
    )


class _Manifest(BaseModel):
    targets: tuple[_Target, ...]
    dependencies: tuple[_PackageDependency, ...]


def _relative(path: str) -> PurePosixPath:
    relative = PurePosixPath(path)
    if not relative.parts or relative.is_absolute() or ".." in relative.parts:
        raise ValueError("Unsupported SwiftPM input path")
    return relative


def _within(path: PurePosixPath, roots: tuple[str, ...]) -> bool:
    return any(path.is_relative_to(_relative(root)) for root in roots)


_STAGED_CHANGE_ARGS = (
    "git",
    "-c",
    "core.fsmonitor=false",
    "diff",
    "--raw",
    "-z",
    "--no-renames",
    "--no-ext-diff",
    "--ignore-submodules=none",
    "--no-relative",
)


def _changed_paths(
    root: Path, base: str, tree: str | None
) -> tuple[PurePosixPath, ...]:
    refs = [base, tree] if tree is not None else [base]
    diff = subprocess.check_output(
        [*_STAGED_CHANGE_ARGS, *refs, "--"],
        cwd=root,
        stderr=subprocess.DEVNULL,
        timeout=5,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
    )
    return swift_change_paths(diff)


def swift_change_paths(diff: bytes) -> tuple[PurePosixPath, ...]:
    """Parse the same raw changes from the index preview or a verified candidate."""
    # BELIEF: NUL-delimited raw output without rename detection pairs each
    # metadata record with one path and ends with a trailing NUL.
    fields = diff.split(b"\0")[:-1]
    changed: list[PurePosixPath] = []
    for metadata, path in zip(fields[::2], fields[1::2], strict=True):
        old_mode, new_mode, _, _, status = metadata.removeprefix(b":").split()
        if {old_mode, new_mode} - _FILE_MODES or status not in {b"A", b"D", b"M"}:
            raise ValueError("Unsupported staged change for Swift test impact")
        changed.append(_relative(path.decode()))
    return tuple(changed)


def _configuration(path: PurePosixPath) -> bool:
    return (
        len(path.parts) == 1
        or path.parts[0] in _CONFIG_DIRECTORIES
        or path.suffix in _CONFIG_SUFFIXES
        or path.name in {"Package.swift", "Package.resolved"}
        or path.name.startswith("Package@swift-")
    )


def _dump_package(root: Path) -> bytes:
    # AI: dump-package evaluates only the manifest. Keep its scratch and cache
    # separate from the build products used by the real test invocation.
    with TemporaryDirectory(prefix="cortex-swift-impact-") as directory:
        return subprocess.check_output(
            [
                "swift",
                "package",
                "--scratch-path",
                directory,
                "--cache-path",
                directory,
                "--config-path",
                directory,
                "--security-path",
                directory,
                "--manifest-cache",
                "none",
                "dump-package",
            ],
            cwd=root,
            stderr=subprocess.DEVNULL,
            timeout=15,
        )


def _dependency_name(
    dependency: dict[str, tuple[object, ...]], targets: set[str], packages: set[str]
) -> str | None:
    if len(dependency) != 1:
        raise ValueError("Ambiguous SwiftPM target dependency")
    kind, fields = next(iter(dependency.items()))
    match kind, fields:
        case ("target" | "byName", (str(name), *_)) if name in targets:
            return name
        case ("plugin", (str(name), None)) if name in targets:
            return name
        case ("plugin", (str(), str(package))) if package.casefold() in packages:
            return None
        case ("product", (str(), str(package), *_)) if package.casefold() in packages:
            return None
        case _:
            raise ValueError("Unresolved SwiftPM target dependency")


def _dependents(manifest: _Manifest) -> dict[str, set[str]]:
    names = {target.name for target in manifest.targets}
    if len(names) != len(manifest.targets):
        raise ValueError("Ambiguous SwiftPM target names")
    packages = {
        package.identity.casefold()
        for dependency in manifest.dependencies
        for package in dependency.source_control
    }
    dependents: dict[str, set[str]] = defaultdict(set)
    for target in manifest.targets:
        # AI: Include conditional edges unconditionally to overestimate impact.
        for dependency in (*target.dependencies, *target.plugins):
            if (name := _dependency_name(dependency, names, packages)) is not None:
                dependents[name].add(target.name)
    return dependents


def _target_for_path(
    path: PurePosixPath, directories: tuple[tuple[PurePosixPath, _Target], ...]
) -> _Target | None:
    owners = [
        (directory, target)
        for directory, target in directories
        if path.is_relative_to(directory)
    ]
    if len(owners) != 1:
        return None
    directory, target = owners[0]
    if target.kind not in {
        _TargetKind.REGULAR,
        _TargetKind.EXECUTABLE,
        _TargetKind.TEST,
    }:
        return None
    # AI: Test support outside a test target can read or expose common inputs.
    if directory.parts[0] == "Tests" and target.kind is not _TargetKind.TEST:
        return None
    return target if target.owns_input(path.relative_to(directory)) else None


def _reachable(seeds: set[str], dependents: dict[str, set[str]]) -> set[str]:
    affected = set(seeds)
    pending = list(seeds)
    while pending:
        unseen = dependents.get(pending.pop(), set()) - affected
        affected.update(unseen)
        pending.extend(unseen)
    return affected


def _propose(
    manifest: _Manifest, changed: tuple[PurePosixPath, ...]
) -> SwiftTestImpact:
    dependents = _dependents(manifest)
    directories = tuple((target.directory(), target) for target in manifest.targets)
    tests = {
        target.name for target in manifest.targets if target.kind is _TargetKind.TEST
    }
    owners = [(path, _target_for_path(path, directories)) for path in changed]
    if any(target is None for _, target in owners):
        return SwiftTestImpact(
            reason="shared-or-unknown-input", total_test_targets=len(tests)
        )
    known = [(path, target) for path, target in owners if target is not None]
    return _propose_known(known, tests, dependents)


def _propose_known(
    known: list[tuple[PurePosixPath, _Target]],
    tests: set[str],
    dependents: dict[str, set[str]],
) -> SwiftTestImpact:
    owners = {target.name for _, target in known}
    affected = _reachable(owners, dependents) & tests
    if affected and owners <= tests:
        return _test_only_impact(known, affected, len(tests), affected == owners)
    if not affected or affected == tests:
        return SwiftTestImpact(
            reason="no-reduced-test-set", total_test_targets=len(tests)
        )
    return SwiftTestImpact(
        scope=_Scope.AFFECTED,
        reason="target-dependencies",
        proposed_test_targets=tuple(sorted(affected)),
        total_test_targets=len(tests),
        production_files=_production_files(known),
    )


def _test_only_impact(
    known: list[tuple[PurePosixPath, _Target]],
    affected: set[str],
    total: int,
    local: bool,
) -> SwiftTestImpact:
    files = (
        {str(path): target.name for path, target in known}
        if local and all(path.suffix == ".swift" for path, _ in known)
        else {}
    )
    return SwiftTestImpact(
        scope=_Scope.AFFECTED,
        reason="test-only-inputs",
        proposed_test_targets=tuple(sorted(affected)),
        total_test_targets=total,
        test_files=files,
        test_only=True,
    )


def _production_files(known: list[tuple[PurePosixPath, _Target]]) -> tuple[str, ...]:
    return tuple(
        sorted(
            str(path)
            for path, target in known
            if target.kind is not _TargetKind.TEST
            and path.suffix.lower() in _COMPILED_SUFFIXES
        )
    )


def swift_preflight_base(root: Path) -> str:
    """Read HEAD only when the working diff accounts for all tracked inputs."""

    def git(*args: str) -> bytes:
        return subprocess.check_output(
            ["git", "-c", "core.fsmonitor=false", *args],
            cwd=root,
            stderr=subprocess.DEVNULL,
            timeout=5,
        )

    if Path(os.fsdecode(git("rev-parse", "--show-toplevel").rstrip(b"\n"))) != root:
        raise ValueError("Swift preflight must run at the repository root")
    if git("ls-files", "--others", "--exclude-standard", "-z") or any(
        entry[:1] != b"H" for entry in git("ls-files", "-v", "-z").split(b"\0") if entry
    ):
        raise ValueError("Untracked or masked Swift preflight inputs")
    return git("rev-parse", "--verify", "HEAD").decode().strip()


def swift_test_fallback(changed: tuple[PurePosixPath, ...]) -> SwiftTestImpact | None:
    """Return known full-suite decisions before evaluating any package code."""
    if not changed:
        return SwiftTestImpact(reason="no-staged-changes")
    if any(_configuration(path) for path in changed):
        return SwiftTestImpact(reason="project-configuration-or-root-input")
    return None


def analyze_swift_test_impact(
    root: Path, candidate: StagedCandidate | None, *, base: str | None = None
) -> SwiftTestImpact:
    """Read the staged tree or the working diff, falling back on unknown inputs."""
    try:
        package = root / "Package.swift"
        if package.is_symlink() or not package.is_file():
            return SwiftTestImpact(reason="unsupported-project-layout")
        if candidate is not None and candidate.tree is not None:
            changed = _changed_paths(root, candidate.head, candidate.tree)
        elif candidate is None and base is not None:
            changed = _changed_paths(root, base, None)
        else:
            return SwiftTestImpact(reason="missing-change-baseline")
        if fallback := swift_test_fallback(changed):
            return fallback
        return _propose(_Manifest.model_validate_json(_dump_package(root)), changed)
    except (OSError, ValueError, subprocess.SubprocessError):
        return SwiftTestImpact(reason="input-or-dependency-discovery-failed")
