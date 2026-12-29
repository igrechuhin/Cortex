"""One durable release pointer shared by managed Codex and Claude launches."""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import BaseModel, ConfigDict, Field

from cortex.experience.decision_authority import DecisionId
from cortex.experience.update_review import UpdateDifference
from cortex.setup.uv_launch import UvLaunchDirectories
from cortex.tools.session.runtime_capabilities import Digest, Revision


class Release(BaseModel):
    model_config = ConfigDict(frozen=True)
    wheel: Path
    checksum: Digest
    revision: Revision | None = None
    build: Digest | None = None
    synapse: Revision | None = None
    requires_review: bool = False


class Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    difference: UpdateDifference
    candidate: Release | None = None


class ReviewCheckpoint(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    request_id: DecisionId
    request_digest: Digest
    proposal: Proposal


class Installation(BaseModel):
    model_config = ConfigDict(validate_assignment=True, extra="forbid")
    source: Path
    bootstrap: Path
    directories: UvLaunchDirectories | None
    policy: Digest
    policy_assets: dict[str, str] = Field(default_factory=dict)
    active: Release
    trying: bool = False
    previous: Release | None = None
    pending: Release | None = None
    review: ReviewCheckpoint | None = None
    available: Revision | None = None
    checked_out: Revision | None = None
    failures: int = Field(default=0, ge=0, le=8)
    retry_at: float = 0
    outcome: str = Field(default="awaiting host enrollment", max_length=128)

    def pending_review(self, release: Release) -> ReviewCheckpoint | None:
        # AI: Loss of a checkpoint must never turn a reviewed trial into an automatic one.
        if release.requires_review and self.review is None:
            raise ValueError("Missing managed review")
        return self.review

    @classmethod
    def read(cls, home: Path) -> "Installation":
        return cls.model_validate(json.loads((home / "installation.json").read_bytes()))

    def save(self, home: Path) -> None:
        # AI: Publish the fallback and new target in the same crash-safe record.
        with NamedTemporaryFile(dir=home, delete=False) as stream:
            _ = stream.write(self.model_dump_json().encode())
            stream.flush()
            os.fsync(stream.fileno())
        _ = Path(stream.name).replace(home / "installation.json")
        directory = os.open(home, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def set_paused(home: Path, paused: bool) -> None:
    marker = home / "paused"
    if paused:
        marker.touch(mode=0o600)
    else:
        marker.unlink(missing_ok=True)
