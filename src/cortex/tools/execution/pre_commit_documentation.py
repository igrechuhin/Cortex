"""Classify staged documentation for the ordered Commit worker."""

import os
import re
import stat
import subprocess
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.plan_identity import is_plan_document
from cortex.tools.execution.pre_commit_final_tree import StagedCandidate

DOCUMENTATION_ONLY = "documentation_only"
NOT_APPLICABLE = "not_applicable"
_MEMORY_DOCUMENTS = frozenset({"activeContext.md", "progress.md", "roadmap.md"})
_DOC_SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*\.md")
_MARKDOWN_START = re.compile(
    r"\A(?:---\r?\n.*?\r?\n---\r?\n)?(?:<!-- memory_type: [a-z_]+ -->\r?\n)?"
    + r"\s*#{1,6} [^\r\n]+",
    re.DOTALL,
)


class DocumentationCommitVerdict(BaseModel):
    """Record the checked paths bound to an authorized candidate."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    documentation_paths: tuple[str, ...] = Field(min_length=1)

    def passed(self) -> bool:
        """Require a nonempty and unambiguous set of checked paths."""
        return tuple(sorted(set(self.documentation_paths))) == self.documentation_paths

    def report(self) -> dict[str, object]:
        """Expose the scope without recording any executable coverage."""
        return {
            "commit_scope": DOCUMENTATION_ONLY,
            "documentation_paths": list(self.documentation_paths),
            "test_scope": NOT_APPLICABLE,
            "coverage_scope": NOT_APPLICABLE,
            "full_suite_validated": False,
        }


def _git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(
        [
            "git",
            "--no-replace-objects",
            "--no-optional-locks",
            "-c",
            "core.fsmonitor=false",
            *args,
        ],
        cwd=root,
        stderr=subprocess.DEVNULL,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1"},
        timeout=10,
    )


def _trusted_path(root: Path, path: Path) -> bool:
    memory = get_cortex_path(root, CortexResourceType.MEMORY_BANK)
    if path.parent == memory:
        return path.name in _MEMORY_DOCUMENTS
    if _DOC_SLUG.fullmatch(path.name) is None:
        return False
    if path.parent == get_cortex_path(root, CortexResourceType.PLANS):
        return is_plan_document(path) and not path.name.startswith("draft-")
    return path.parent == root / "docs" / "design"


def _markdown_blob(root: Path, blob: bytes) -> bytes:
    content = _git(root, "cat-file", "blob", blob.decode("ascii"))
    if b"\0" in content or _MARKDOWN_START.match(content.decode("utf-8")) is None:
        raise ValueError("Expected an authored Markdown document")
    return content


def _verified_document(root: Path, metadata: bytes, raw_path: bytes) -> str:
    old_mode, new_mode, old_blob, new_blob, status = metadata.split()
    if new_mode != b"100644" or (old_mode, status) not in {
        (b":000000", b"A"),
        (b":100644", b"M"),
    }:
        raise ValueError("Unsupported staged documentation change")
    relative = raw_path.decode("utf-8")
    path = root / relative
    if (
        not _trusted_path(root, path)
        or path.resolve(strict=True) != path
        or not stat.S_ISREG(path.lstat().st_mode)
    ):
        raise ValueError("Expected a regular file in a trusted documentation path")
    if status == b"M":
        _ = _markdown_blob(root, old_blob)
    if path.read_bytes() != _markdown_blob(root, new_blob):
        raise ValueError("The working Markdown differs from the staged blob")
    return relative


def staged_changes(root: Path, *, revisions: tuple[str, str] | None = None) -> bytes:
    """Read the index directly for previews and the exact verified tree for Commit."""
    comparison = revisions if revisions is not None else ("--cached",)
    return _git(
        root,
        "diff",
        "--raw",
        "-z",
        "--no-renames",
        "--no-ext-diff",
        "--ignore-submodules=none",
        "--no-relative",
        "--no-abbrev",
        *comparison,
        "--",
    )


def documentation_commit_paths(
    root: Path, candidate: StagedCandidate
) -> tuple[str, ...]:
    """Return paths only when every change in the exact staged tree is documentation."""
    try:
        root = root.resolve(strict=True)
        if candidate.root != str(root) or candidate.tree is None:
            return ()
        raw = staged_changes(root, revisions=(candidate.head, candidate.tree))
        return documentation_paths_from_diff(root, raw)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return ()


def documentation_paths_from_diff(root: Path, raw: bytes) -> tuple[str, ...]:
    """Use the same staged paths, blobs and modes for execution and preview."""
    try:
        if not raw.endswith(b"\0"):
            return ()
        fields = raw.split(b"\0")[:-1]
        return tuple(
            sorted(
                _verified_document(root, metadata, path)
                for metadata, path in zip(fields[::2], fields[1::2], strict=True)
            )
        )
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return ()
