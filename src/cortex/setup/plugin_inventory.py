"""Derive a local plugin inventory before opening any candidate distribution."""

from __future__ import annotations

import hashlib
import json
import tomllib
from email.parser import BytesParser
from enum import StrEnum
from pathlib import Path
from zipfile import ZipFile

from pydantic import BaseModel, ConfigDict, Field

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.runtime_state_git import runtime_git
from cortex.experience.workflow_identity import digest
from cortex.setup.plugin_package import (
    WORKFLOWS,
    manifest_files,
    marketplace_file,
    skill_files,
)
from cortex.setup.uv_launch import UvLaunchDirectories
from cortex.tools.session.runtime_build import package_digest
from cortex.tools.session.runtime_capabilities import Digest, Revision

_REPORT = "docs/guides/synapse-final-report-templates.md"
_INCLUDE_ALL: frozenset[str] = frozenset()
_IGNORED = frozenset({".git", "__pycache__", ".DS_Store"})
_MAX_BYTES = 128 * 1024 * 1024


class PluginMismatch(ValueError):
    """A bounded diagnostic constructed from local expectations."""


class PluginHost(StrEnum):
    CLAUDE = "claude"
    CODEX = "codex"


class WorkflowCheck(BaseModel):
    prompt: str
    pipeline: str | None = None
    plan: frozenset[str] = Field(default_factory=frozenset[str])


# AI: Independent client scenarios make a missing workflow or check visible
# even when the assembler and host output both omit it.
SCENARIOS = {
    "plan": WorkflowCheck(prompt="plan.md", plan=frozenset({"create", "register"})),
    "do": WorkflowCheck(
        prompt="do-loop.md",
        pipeline="implement",
        plan=frozenset({"graph", "get", "enrich", "complete"}),
    ),
    "commit": WorkflowCheck(prompt="commit.md", pipeline="commit"),
    "review": WorkflowCheck(prompt="review.md", pipeline="review"),
}


def verify_scenarios() -> None:
    for name in sorted(WORKFLOWS.keys() | SCENARIOS.keys()):
        check = SCENARIOS.get(name)
        if not check or check.prompt != WORKFLOWS.get(name):
            raise ValueError(f"Missing or incompatible workflow check: {name}")
        if not check.pipeline and not check.plan:
            raise ValueError(f"Empty workflow check: {name}")


def file_digest(path: Path) -> str:
    if path.is_symlink() or not path.is_file() or path.stat().st_size > _MAX_BYTES:
        raise ValueError("Expected a bounded regular file")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _tree(root: Path, ignored: frozenset[str] = _INCLUDE_ALL) -> dict[str, str]:
    if not root.is_dir() or root.is_symlink():
        raise ValueError("Missing or linked package directory")
    result: dict[str, str] = {}
    pending = [root]
    while pending:
        for item in pending.pop().iterdir():
            if item.name in ignored:
                continue
            if item.is_symlink():
                raise ValueError("Unexpected link in package")
            if item.is_dir():
                pending.append(item)
            else:
                result[item.relative_to(root).as_posix()] = file_digest(item)
    return result


def _verify_wheel(source: Path, wheel: Path, version: str) -> None:
    expected = _tree(source, _IGNORED)
    prefix = f"cortex-{version}.dist-info/"
    with ZipFile(wheel) as archive:
        entries = [item for item in archive.infolist() if not item.is_dir()]
        names = {item.filename for item in entries}
        if len(names) != len(entries) or sum(x.file_size for x in entries) > _MAX_BYTES:
            raise ValueError("Ambiguous or oversized Cortex wheel")
        if prefix + "METADATA" not in names or not wheel.name.startswith(
            f"cortex-{version}-"
        ):
            raise ValueError("Unexpected wheel metadata or version")
        meta = BytesParser().parsebytes(archive.read(prefix + "METADATA"))
        if meta.get_all("Name") != ["cortex"] or meta.get_all("Version") != [version]:
            raise ValueError("Unexpected wheel metadata")
        for name in sorted(names):
            if name.startswith(prefix) and "/" not in name[len(prefix) :]:
                continue
            if (
                not name.startswith("cortex/")
                or expected.pop(name[7:], None)
                != hashlib.sha256(archive.read(name)).hexdigest()
            ):
                raise ValueError("Unexpected wheel contents")
    if expected:
        raise ValueError(f"Missing wheel file: {min(expected)}")


def _assets(source: Path, synapse: Path, wheel: Path) -> dict[str, str]:
    assets = {"synapse/" + k: v for k, v in _tree(synapse, _IGNORED).items()}
    assets[_REPORT] = file_digest(source / _REPORT)
    assets["dist/" + wheel.name] = file_digest(wheel)
    for name, body in skill_files(synapse).items():
        assets[name] = hashlib.sha256(body).hexdigest()
    return assets


def _json_hash(data: dict[str, object]) -> str:
    return hashlib.sha256((json.dumps(data, indent=2) + "\n").encode()).hexdigest()


class _Metadata(BaseModel):
    name: str
    version: str


class PluginInventory(BaseModel):
    """Build inputs are trusted by the caller, never inferred from a candidate."""

    model_config = ConfigDict(frozen=True)
    revision: Revision
    synapse_revision: Revision
    build: Digest
    wheel_name: str
    version: str
    assets: dict[str, Digest]
    directories: UvLaunchDirectories | None

    @classmethod
    def capture(
        cls, source: Path, wheel: Path, directories: UvLaunchDirectories | None = None
    ) -> PluginInventory:
        verify_scenarios()
        synapse = get_cortex_path(source, CortexResourceType.SYNAPSE)
        revision = runtime_git(source, "rev-parse", "--verify", "HEAD").decode().strip()
        pin = "HEAD:" + synapse.relative_to(source).as_posix()
        expected = runtime_git(source, "rev-parse", "--verify", pin)
        if runtime_git(synapse, "rev-parse", "--verify", "HEAD") != expected:
            raise ValueError("Unexpected Synapse revision")
        metadata = tomllib.loads(
            (source / "pyproject.toml").read_text(encoding="utf-8")
        )
        project = _Metadata.model_validate(metadata.get("project"))
        package = source / "src/cortex"
        build = package_digest(package)
        if project.name != "cortex" or build is None:
            raise ValueError("Unknown Cortex source identity")
        assets = _assets(source, synapse, wheel)
        _verify_wheel(package, wheel, project.version)
        return cls(
            revision=revision,
            synapse_revision=expected.decode().strip(),
            build=build,
            wheel_name=wheel.name,
            version=project.version,
            assets=assets,
            directories=directories,
        )

    @property
    def wheel_digest(self) -> str:
        return self.assets["dist/" + self.wheel_name]

    def fingerprint(self) -> str:
        return digest(self.model_dump(mode="json"))

    def check_bundle(
        self, host: PluginHost, original: Path, installed: Path | None = None
    ) -> None:
        """Check generated host assets against their independent source inputs."""
        manifests = manifest_files(
            original, host, Path(self.wheel_name), self.version, self.directories
        )
        generated = {name: _json_hash(body) for name, body in manifests.items()}
        expected = {**self.assets, **generated}
        observed = _tree(installed or original)
        for name, value in sorted(expected.items()):
            if observed.get(name) != value:
                raise PluginMismatch(f"{host} bundle mismatch: {name}")
        if observed.keys() != expected.keys():
            raise PluginMismatch(f"Unexpected {host} bundle files")

    def check_catalog(self, host: PluginHost, marketplace: Path) -> None:
        relative, data = marketplace_file(host)
        if file_digest(marketplace / relative) != _json_hash(data):
            raise PluginMismatch(f"Unexpected {host} marketplace")
