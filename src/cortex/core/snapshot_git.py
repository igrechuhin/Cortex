"""Read-only Git evidence for workflow file snapshots."""

import hashlib
import subprocess
from pathlib import Path

from pydantic import BaseModel, ConfigDict

from cortex.core.runtime_state_git import git_metadata_directory, runtime_git


class SnapshotGit(BaseModel):
    """A named branch, its immutable starting revision and the affected index."""

    model_config = ConfigDict(extra="forbid")
    repository: Path
    branch: str
    head: str
    index: str

    @classmethod
    def capture(cls, root: Path, paths: list[str]) -> "SnapshotGit | None":
        metadata = git_metadata_directory(root)
        if metadata is None:
            return None
        try:
            branch = runtime_git(root, "symbolic-ref", "HEAD").decode().strip()
            head = runtime_git(root, "rev-parse", "--verify", "HEAD").decode().strip()
            index = runtime_git(root, "ls-files", "-v", "--stage", "-z", "--", *paths)
        except subprocess.SubprocessError as exc:
            raise ValueError("Cannot verify Git snapshot") from exc
        return cls(
            repository=metadata,
            branch=branch,
            head=head,
            index=hashlib.sha256(index).hexdigest(),
        )

    @staticmethod
    def verify(root: Path, paths: list[str], before: "SnapshotGit | None") -> None:
        current = SnapshotGit.capture(root, paths)
        if current == before:
            return
        if current is None or before is None or current.repository != before.repository:
            raise ValueError("Repository changed")
        if current.branch != before.branch or current.index != before.index:
            raise ValueError("Branch or affected index entries changed")
        try:
            _ = runtime_git(
                root,
                "--no-replace-objects",
                "merge-base",
                "--is-ancestor",
                before.head,
                current.head,
            )
            # AI: A commit followed by a revert has no net diff but still breaks ownership.
            touched = runtime_git(
                root,
                "--no-replace-objects",
                "rev-list",
                "--full-history",
                "-1",
                f"{before.head}..{current.head}",
                "--",
                *paths,
            )
        except subprocess.SubprocessError as exc:
            raise ValueError("Rewritten or unverifiable history") from exc
        if touched:
            raise ValueError("Affected path changed in Git history")
