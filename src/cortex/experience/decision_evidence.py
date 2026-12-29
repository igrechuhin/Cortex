"""Complete, versioned manifest of an operator decision's review subject."""

from __future__ import annotations

import hashlib
from enum import StrEnum
from pathlib import Path
from typing import Annotated

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from cortex.core.runtime_state_git import project_state_key, runtime_git
from cortex.core.snapshot_image import MAX_PATHS, FileSnapshot, checked_path
from cortex.experience.decision_authority import (
    DecisionDigest,
    DecisionId,
    decision_time,
)
from cortex.experience.models import new_experience_id
from cortex.experience.update_review import UpdateDifference
from cortex.experience.workflow_identity import digest

_Name = Annotated[str, Field(pattern=r"^[\w.:-]{1,128}$")]
_Location = Annotated[str, Field(min_length=1, max_length=1024)]
_GitObject = Annotated[str, Field(pattern=r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")]


class _Immutable(BaseModel):
    model_config = ConfigDict(
        extra="forbid", strict=True, frozen=True, hide_input_in_errors=True
    )


class DecisionSubject(_Immutable):
    run_id: _Name
    step_id: _Name
    attempt_id: _Name
    action: _Name
    scope: str = Field(
        min_length=1, max_length=512, pattern=r"^\S(?:[^\x00-\x1f]*\S)?$"
    )


class Candidate(StrEnum):
    COMMIT = "commit"
    STAGED = "staged"


class ReviewInputs(_Immutable):
    expires_at: AwareDatetime
    plan: _Location | None = None
    materials: tuple[_Location, ...] = Field(default=(), max_length=MAX_PATHS)
    candidate: Candidate | None = None


class Material(_Immutable):
    path: str
    exists: bool
    sha256: DecisionDigest | None
    mode: int
    identity: tuple[int, int, int] | None


def _material(root: Path, name: str) -> Material:
    location = Path(name)
    if location.is_absolute() or str(location) != name:
        raise ValueError("Expected a canonical project-relative path")
    # AI: Reject aliases and hard links, including a new link at an absent target.
    target = checked_path(root, location)
    image = FileSnapshot.from_path(target)
    raw = image.content
    return Material(
        path=str(target),
        exists=raw is not None,
        sha256=hashlib.sha256(raw).hexdigest() if raw is not None else None,
        mode=image.mode,
        identity=image.identity,
    )


class ReviewManifest(_Immutable):
    version: int = Field(default=1, ge=1, le=1)
    plan: Material | None
    files: tuple[Material, ...]
    commit: _GitObject | None = None
    staged_tree: _GitObject | None = None

    @classmethod
    def capture(cls, root: Path, inputs: ReviewInputs) -> ReviewManifest:
        plan = _material(root, inputs.plan) if inputs.plan else None
        if plan is not None and not plan.exists:
            raise ValueError("Missing reviewed plan")
        files = tuple(_material(root, item) for item in inputs.materials)
        commit = tree = None
        if inputs.candidate:
            commit = (
                runtime_git(root, "rev-parse", "--verify", "HEAD^{commit}")
                .decode()
                .strip()
            )
        if inputs.candidate == Candidate.STAGED:
            tree = runtime_git(root, "write-tree").decode().strip()
        return cls(plan=plan, files=files, commit=commit, staged_tree=tree)


class DecisionRequest(_Immutable):
    request_id: DecisionId = Field(default_factory=new_experience_id)
    project: DecisionDigest
    pipeline: str
    subject: DecisionSubject
    inputs: ReviewInputs
    manifest: ReviewManifest
    round: int = Field(ge=1)
    generation: int = Field(ge=1)
    previous_id: DecisionId | None
    workflow_binding: DecisionDigest | None = None
    update: UpdateDifference | None = None
    created_at: AwareDatetime = Field(default_factory=decision_time)

    @classmethod
    def capture(
        cls,
        root: Path,
        pipeline: str,
        subject: DecisionSubject,
        inputs: ReviewInputs,
        previous: DecisionRequest | None = None,
        *,
        revision: bool = False,
        workflow_binding: str | None = None,
    ) -> DecisionRequest:
        root = root.resolve(strict=True)
        if pipeline == "commit" and inputs.candidate != Candidate.STAGED:
            raise ValueError("Commit review requires the staged tree")
        if inputs.expires_at <= decision_time():
            raise ValueError("Request already expired")
        return cls(
            project=project_state_key(root),
            pipeline=pipeline,
            subject=subject,
            inputs=inputs,
            manifest=ReviewManifest.capture(root, inputs),
            round=previous.round + int(revision) if previous else 1,
            generation=previous.generation + 1 if previous else 1,
            previous_id=previous.request_id if previous else None,
            workflow_binding=(
                previous.workflow_binding if previous else workflow_binding
            ),
        )

    def fingerprint(self) -> str:
        # AI: Standalone decisions issued before workflow support retain their digest.
        exclude = {"workflow_binding"} if self.workflow_binding is None else set[str]()
        if self.update is None:
            exclude.add("update")
        return digest(self.model_dump(mode="json", exclude=exclude))

    def binding(self) -> str:
        return digest(
            [self.project, self.pipeline, self.subject.model_dump(mode="json")]
        )
