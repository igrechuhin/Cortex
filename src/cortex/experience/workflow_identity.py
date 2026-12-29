"""Immutable execution inputs. Persist digests and canonical targets, never bodies."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.project_session_config import load_project_session_config
from cortex.core.quality_gate_config import (
    load_quality_gate_config,
    staged_final_enabled,
)
from cortex.core.schema_loader import (
    SchemaNotFoundError,
    bundled_workflow_schema_dir,
    load_schema,
)
from cortex.core.workflow_entries import (
    WorkflowEntry,
    workflow_entries,
    workflow_package_root,
    workflow_prompts,
)
from cortex.experience.workflow_dependencies import (
    DependencyOrigin,
    SourceIdentity,
    WorkflowDependency,
    check_dependencies,
    collect_dependencies,
    source_identity,
)

MAX_TIMEOUT = 4 * 3600


class WorkflowOptions(BaseModel):
    """Additional project sources loaded by the caller and effective retry limits."""

    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    sources: list[str] = Field(default_factory=list, max_length=64)
    prompt_sources: list[str] = Field(default_factory=list, max_length=64)
    dependencies: list[WorkflowDependency] = Field(
        default_factory=list[WorkflowDependency], max_length=128
    )
    entry: WorkflowEntry | None = None
    retry_limit: int = Field(default=3, ge=0, le=100)
    timeout_seconds: int = Field(default=MAX_TIMEOUT, gt=0, le=MAX_TIMEOUT)

    @field_validator("entry", mode="before")
    @classmethod
    def parse_entry(cls, value: object) -> WorkflowEntry | None:
        return None if value is None else WorkflowEntry(value)


def digest(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def _schema_inputs(root: Path) -> tuple[list[SourceIdentity], str]:
    config = load_project_session_config(root)
    paths: list[Path] = []
    try:
        schema = load_schema(config.workflow_schema, root, loaded_sources=paths)
    except (SchemaNotFoundError, ValueError, yaml.YAMLError) as exc:
        raise ValueError("Workflow schema unavailable") from exc
    bundled = bundled_workflow_schema_dir()
    local = get_cortex_path(root, CortexResourceType.SCHEMAS)
    sources = [
        (
            source_identity(path, bundled, DependencyOrigin.PACKAGE)
            if path.parent == bundled
            else source_identity(path, local)
        )
        for path in paths
    ]
    # AI: conditional phases can read project settings. For an unconditional
    # schema unrelated preferences cannot change which phases execute.
    conditional = any(phase.condition for phase in schema.phases)
    settings = config.model_dump(mode="json") if conditional else config.workflow_schema
    return sources, digest(settings)


def _dependencies(
    base: Path, locations: list[str], package: Path | None = None
) -> list[SourceIdentity]:
    sources: list[SourceIdentity] = []
    for location in locations:
        if Path(location).is_absolute() or ".." in Path(location).parts:
            raise ValueError("Expected project-relative workflow dependency")
        if package and not base.resolve().is_relative_to(package.resolve()):
            raise ValueError("Prompt directory outside workflow package")
        origin = DependencyOrigin.PACKAGE if package else DependencyOrigin.PROJECT
        sources.append(source_identity(base / location, base, origin))
    return sources


def _workflow_sources(
    root: Path, pipeline: str, options: WorkflowOptions
) -> list[SourceIdentity]:
    package = workflow_package_root()
    prompts = workflow_prompts(root, package)
    runtime = Path(__file__).parent.parent / "tools" / "session" / "phase_contracts.py"
    sources = [source_identity(runtime, runtime.parent, DependencyOrigin.PACKAGE)]
    origin = DependencyOrigin.PACKAGE if package else DependencyOrigin.PROJECT
    for path in workflow_entries(pipeline, options.entry, prompts, package):
        try:
            sources.append(source_identity(path, package or prompts, origin))
        except OSError as exc:
            raise ValueError("Workflow entry missing or unreadable") from exc
    sources.extend(_dependencies(prompts, options.prompt_sources, package))
    sources.extend(_dependencies(root, options.sources))
    return sources


def _candidate(root: Path, pipeline: str) -> str | None:
    if pipeline != "commit" or not (root / ".git").exists():
        return None
    # AI: ls-files identifies the staged blobs without writing a Git tree.
    identity = hashlib.sha256()
    for args in (
        ("rev-parse", "--verify", "--quiet", "HEAD"),
        ("ls-files", "-s", "-z"),
    ):
        result = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
            cwd=root,
            capture_output=True,
            timeout=5,
            check=False,
        )
        if result.returncode and not (
            result.returncode == 1 and args[0] == "rev-parse"
        ):
            raise ValueError("Cannot establish staged candidate identity")
        identity.update(result.stdout)
    return identity.hexdigest()


def _settings(root: Path, schema_settings: str) -> str:
    config = load_quality_gate_config(root)
    policy = digest(
        [config.model_dump(mode="json"), staged_final_enabled(root, config)]
    )
    return digest([policy, schema_settings])


class WorkflowIdentity(BaseModel):
    """Only the selected plan and execution sources affect continuation."""

    options: WorkflowOptions
    sources: list[SourceIdentity]
    loaded: list[SourceIdentity] | None = Field(default=None, max_length=128)
    settings: str
    candidate: str | None
    plan: SourceIdentity | None = None
    scope_digest: str | None = None

    @classmethod
    def capture(
        cls, root: Path, pipeline: str, options: WorkflowOptions
    ) -> WorkflowIdentity:
        schema_sources, schema_settings = _schema_inputs(root)
        return cls(
            sources=_workflow_sources(root, pipeline, options) + schema_sources,
            loaded=collect_dependencies(root, options.dependencies),
            options=options,
            settings=_settings(root, schema_settings),
            candidate=_candidate(root, pipeline),
        )

    def validate_scope(self, payload: dict[str, object]) -> str:
        scope = payload.get("scope") or payload.get("selected_step")
        if not isinstance(scope, str) or not scope.strip():
            raise ValueError("Missing workflow scope")
        observed = digest(scope.strip())
        if self.scope_digest is not None and self.scope_digest != observed:
            raise ValueError("Selection differs from workflow scope")
        return observed

    def bind_plan(self, root: Path, payload: dict[str, object]) -> None:
        location = payload.get("plan_file")
        self.scope_digest = self.validate_scope(payload)
        if isinstance(location, str) and location:
            observed = source_identity(
                root / location, get_cortex_path(root, CortexResourceType.PLANS)
            )
            if self.plan and self.plan != observed:
                raise ValueError("Selected plan changed")
            self.plan = observed

    def check_sources(self, root: Path, pipeline: str, directory: Path | None) -> str:
        """Validate procedure files without freezing mutable phase settings."""
        try:
            check_dependencies(root, directory, self.loaded)
            schema_sources, schema_settings = _schema_inputs(root)
            observed = _workflow_sources(root, pipeline, self.options) + schema_sources
            declared = collect_dependencies(root, self.options.dependencies)
            if declared and (self.loaded or [])[: len(declared)] != declared:
                raise ValueError("Incomplete workflow dependency evidence")
        except OSError as exc:
            raise ValueError("Workflow source missing or unreadable") from exc
        if [s.target for s in self.sources] != [s.target for s in observed]:
            raise ValueError("Workflow dependency target changed or missing")
        if self.sources != observed:
            raise ValueError("Workflow source digest changed")
        return schema_settings

    def check(self, root: Path, pipeline: str, directory: Path | None = None) -> None:
        schema_settings = self.check_sources(root, pipeline, directory)
        try:
            plan = self.plan
            if (
                plan
                and source_identity(
                    Path(plan.location), get_cortex_path(root, CortexResourceType.PLANS)
                )
                != plan
            ):
                raise ValueError("Selected plan changed")
        except OSError as exc:
            raise ValueError("Workflow source missing or unreadable") from exc
        if self.settings != _settings(root, schema_settings):
            raise ValueError("Execution settings changed")
        if self.candidate != _candidate(root, pipeline):
            raise ValueError("Staged candidate changed")
