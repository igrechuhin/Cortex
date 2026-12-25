"""Immutable execution inputs. Persist digests and canonical targets, never bodies."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field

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

MAX_TIMEOUT = 4 * 3600


class WorkflowOptions(BaseModel):
    """Additional project sources loaded by the caller and effective retry limits."""

    model_config = ConfigDict(extra="forbid", strict=True)
    sources: list[str] = Field(default_factory=list, max_length=64)
    prompt_sources: list[str] = Field(default_factory=list, max_length=64)
    retry_limit: int = Field(default=3, ge=0, le=100)
    timeout_seconds: int = Field(default=MAX_TIMEOUT, gt=0, le=MAX_TIMEOUT)


class SourceIdentity(BaseModel):
    location: str
    target: str
    digest: str


def digest(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def source_identity(path: Path, boundary: Path) -> SourceIdentity:
    target = path.resolve(strict=True)
    if not target.is_relative_to(boundary.resolve()) or not target.is_file():
        raise ValueError("Workflow source outside its allowed directory")
    if target.stat().st_size > 4 * 1024 * 1024:
        raise ValueError("Workflow source too large")
    body = target.read_bytes()
    return SourceIdentity(
        location=str(path.absolute()),
        target=str(target),
        digest=hashlib.sha256(body).hexdigest(),
    )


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
        source_identity(path, bundled if path.parent == bundled else local)
        for path in paths
    ]
    # AI: conditional phases can read project settings. For an unconditional
    # schema unrelated preferences cannot change which phases execute.
    conditional = any(phase.condition for phase in schema.phases)
    settings = config.model_dump(mode="json") if conditional else config.workflow_schema
    return sources, digest(settings)


def _dependencies(base: Path, locations: list[str]) -> list[SourceIdentity]:
    sources: list[SourceIdentity] = []
    for location in locations:
        if Path(location).is_absolute() or ".." in Path(location).parts:
            raise ValueError("Expected project-relative workflow dependency")
        sources.append(source_identity(base / location, base))
    return sources


def _workflow_sources(
    root: Path, pipeline: str, options: WorkflowOptions
) -> list[SourceIdentity]:
    name = "do" if pipeline == "implement" else pipeline
    default = get_cortex_path(root, CortexResourceType.SYNAPSE) / "prompts"
    prompts = Path(os.environ.get("CORTEX_WORKFLOW_ROOT", str(default)))
    # AI: a bare handoff (no installed workflow) still executes the phase contracts.
    runtime = Path(__file__).parent.parent / "tools" / "session" / "phase_contracts.py"
    sources = [source_identity(runtime, runtime.parent)]
    for suffix in (".md", ".wf.js"):
        path = prompts / f"{name}{suffix}"
        if path.exists():
            sources.append(source_identity(path, prompts))
    if "CORTEX_WORKFLOW_ROOT" in os.environ and len(sources) == 1:
        raise ValueError("Configured workflow source missing")
    sources.extend(_dependencies(prompts, options.prompt_sources))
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


def _settings(root: Path) -> str:
    config = load_quality_gate_config(root)
    return digest([config.model_dump(mode="json"), staged_final_enabled(root, config)])


class WorkflowIdentity(BaseModel):
    """Only the selected plan and execution sources affect continuation."""

    options: WorkflowOptions
    sources: list[SourceIdentity]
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
            options=options,
            settings=digest([_settings(root), schema_settings]),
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

    def check(self, root: Path, pipeline: str) -> None:
        try:
            actual = self.capture(root, pipeline, self.options)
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
        if [s.target for s in self.sources] != [s.target for s in actual.sources]:
            raise ValueError("Workflow dependency target changed or missing")
        if self.sources != actual.sources:
            raise ValueError("Workflow source digest changed")
        if self.settings != actual.settings:
            raise ValueError("Execution settings changed")
        if self.candidate != actual.candidate:
            raise ValueError("Staged candidate changed")
