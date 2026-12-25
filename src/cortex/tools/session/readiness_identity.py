"""Compare loaded Cortex with project metadata and Synapse with its staged revision."""

# cspell:ignore DIRC gitdir
from __future__ import annotations

import hashlib
import re
import tomllib
from pathlib import Path

from pydantic import BaseModel, Field

import cortex
from cortex.core.path_resolver import CortexResourceType, get_cortex_path

from .readiness import Finding, Severity, compare

_VERSION = r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,3}(?:(?:a|b|rc)[0-9]{1,4})?"
_REVISION = r"[0-9a-f]{40}"


class _Package(BaseModel):
    name: str = ""
    version: str = ""
    dependencies: list[str] = Field(default_factory=list[str])


def _read(root: Path, path: Path, limit: int) -> bytes:
    if not path.resolve().is_relative_to(root.resolve()) or not path.is_file():
        raise ValueError
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError
    return raw


def _version(value: str) -> str | None:
    return value if re.fullmatch(_VERSION, value) else None


def _project_version(root: Path) -> str | None:
    try:
        metadata = tomllib.loads(_read(root, root / "pyproject.toml", 262144).decode())
        project = _Package.model_validate(metadata.get("project"))
        if project.name.lower() == "cortex":
            return _version(project.version)
        pins = {
            match[1]
            for dep in project.dependencies
            if (match := re.fullmatch(rf"cortex\s*==\s*({_VERSION})", dep, re.I))
        }
        return pins.pop() if len(pins) == 1 else None
    except (OSError, ValueError, RecursionError):
        return None


def _head(root: Path, path: Path) -> str | None:
    git = path / ".git"
    try:
        if git.is_file():
            pointer = _read(root, git, 4096).decode().strip()
            if not pointer.startswith("gitdir: "):
                return None
            git = path / pointer.removeprefix("gitdir: ")
            if not git.resolve().is_relative_to((root / ".git" / "modules").resolve()):
                return None
        value = _read(root, git / "HEAD", 512).decode().strip()
        if value.startswith("ref: "):
            ref = value.removeprefix("ref: ")
            if not re.fullmatch(r"refs/heads/[\w./-]+", ref) or ".." in ref:
                return None
            if (git / ref).exists():
                value = _read(root, git / ref, 128).decode().strip()
            else:
                lines = _read(root, git / "packed-refs", 262144).decode().splitlines()
                value = next((s.split()[0] for s in lines if s.endswith(f" {ref}")), "")
        return value if re.fullmatch(_REVISION, value) else None
    except (OSError, ValueError):
        return None


def _index_entry(raw: bytes, target: bytes) -> str | None:
    # AI: a literal pathname match in an extension or conflicted index is not
    # evidence of a staged submodule. Walk only supported, intact v2/v3 entries.
    if raw[:4] != b"DIRC" or int.from_bytes(raw[4:8]) not in (2, 3):
        return None
    if hashlib.sha1(raw[:-20], usedforsecurity=False).digest() != raw[-20:]:
        return None
    start = 12
    for _ in range(int.from_bytes(raw[8:12])):
        flags = int.from_bytes(raw[start + 60 : start + 62])
        name = start + (64 if flags & 0x4000 else 62)
        end = raw.index(b"\0", name, len(raw) - 20)
        if raw[name:end] == target:
            mode = int.from_bytes(raw[start + 24 : start + 28])
            if mode == 0o160000 and not flags & 0x3000:
                return raw[start + 40 : start + 60].hex()
            return None
        start += ((end - start + 8) // 8) * 8
    return None


def _staged_revision(root: Path, path: Path) -> str | None:
    try:
        raw = _read(root, root / ".git" / "index", 8 * 1024 * 1024)
        return _index_entry(raw, path.relative_to(root).as_posix().encode())
    except (OSError, ValueError):
        return None


def identities(root: Path) -> list[Finding]:
    synapse = get_cortex_path(root, CortexResourceType.SYNAPSE)
    return [
        compare(
            "Cortex",
            _version(cortex.__version__),
            _project_version(root),
            "loaded Cortex package and project metadata",
            "Check the project version or exact dependency pin against the running server.",
            Severity.WARNING,
        ),
        compare(
            "Synapse",
            _head(root, synapse),
            _staged_revision(root, synapse),
            "local HEAD and staged submodule",
            "Confirm the local Synapse revision and the project submodule pin.",
            Severity.WARNING,
        ),
    ]
