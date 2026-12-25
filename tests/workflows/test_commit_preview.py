"""Compare passive previews to the ordered worker with an inert Git boundary."""

import json
import subprocess
from argparse import Namespace
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from cortex.core.usage_context import get_current_project_root, set_current_project_root
from cortex.tools.execution import pre_commit_ordered as ordered
from cortex.tools.execution.pre_commit_descriptive_names import DESCRIPTIVE_NAMES_CHECK
from cortex.tools.execution.pre_commit_documentation import (
    DocumentationCommitVerdict,
    documentation_commit_paths,
)
from cortex.tools.execution.pre_commit_final_tree import StagedCandidate
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from cortex.tools.session.workflow_preview import WorkflowPreview
from tests.workflows.scenarios import Call, Workflow, run_workflow

_DOC = "docs/design/change.md"
_BLOB = b"# Change\n"
_SOURCE = "src/module.py"


class PreviewIndex:
    """Allow only read operations. Never create a repository or invoke Git."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        self.paths: tuple[str, ...] = ()
        self.calls: list[str] = []
        self.raw_mode = "100644"
        self.blob = _BLOB
        self.mutate = False

    def diff(self) -> bytes:
        return b"".join(
            f":000000 {self.raw_mode} 0000 abcd A\0{path}\0".encode()
            for path in self.paths
        )

    def git(
        self, args: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        assert args[0] == "git" and "--no-optional-locks" in args
        assert "core.fsmonitor=false" in args and kwargs["cwd"] == self.root
        name = args[args.index("core.fsmonitor=false") + 1]
        self.calls.append(name)
        match name:
            case "rev-parse":
                value = b"base"
            case "ls-files":
                value = self.diff()
            case "diff":
                value = self.diff()
                if self.mutate:
                    self.paths = ("different",)
            case "cat-file":
                value = self.blob
            case _:
                raise AssertionError(f"Unexpected Git command {name}")
        return subprocess.CompletedProcess(args, 0, stdout=value)

    def snapshot(self) -> tuple[bytes, dict[Path, bytes]]:
        return self.diff(), {
            path: path.read_bytes() for path in self.root.rglob("*") if path.is_file()
        }


@pytest.fixture
def index(tmp_path: Path) -> Iterator[PreviewIndex]:
    current = get_current_project_root()
    fixture = PreviewIndex(tmp_path)
    _ = (fixture.root / ".git").write_bytes(b"marker")
    _ = (fixture.root / "pyproject.toml").write_bytes(b"")
    document = fixture.root / _DOC
    document.parent.mkdir(parents=True)
    _ = document.write_bytes(_BLOB)
    session = fixture.root / ".cortex/.session/existing"
    session.mkdir(parents=True)
    _ = (session / "receipt.json").write_text('{"verified_at":0}')
    set_current_project_root(fixture.root)
    try:
        yield fixture
    finally:
        set_current_project_root(current)


async def _preview(index: PreviewIndex, **options: object) -> WorkflowPreview:
    before = index.snapshot()
    with (
        patch.object(subprocess, "run", index.git),
        patch("cortex.tools.session.pipeline_handoff._dispatch_sync") as dispatch,
        patch.object(ordered, "run_ordered_worker_pass") as run,
        patch.object(ordered, "capture_staged_candidate") as capture,
    ):
        raw = await pipeline_handoff("preview", "commit", data=json.dumps(options))
    result = WorkflowPreview.model_validate_json(raw)
    assert index.snapshot() == before
    dispatch.assert_not_called()
    capture.assert_not_called()
    run.assert_not_called()
    assert result.staged_paths == list(index.paths)
    assert result.authority in result.text and "push" in result.authority
    assert result.candidate and result.candidate in result.text
    assert all(item.reason in result.text for item in result.decisions)
    return result


def _worker_order(index: PreviewIndex, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    candidate = StagedCandidate(
        root=str(index.root), head="base", index_hash="a" * 64, tree="verified"
    )
    actual = [DESCRIPTIVE_NAMES_CHECK]
    with patch.object(subprocess, "run", index.git):
        paths = documentation_commit_paths(index.root, candidate)
    verdict = DocumentationCommitVerdict(documentation_paths=paths) if paths else None

    def record(_checks: object, name: ordered.OrderedCheck, run: object) -> None:
        actual.append(name.value)

    monkeypatch.setattr("cortex.tools.execution.pre_commit_ordered._Pass.run", record)
    monkeypatch.setattr(
        ordered, "capture_staged_candidate", MagicMock(return_value=candidate)
    )
    _ = ordered.run_ordered_worker_pass(
        Namespace(project_root=str(index.root), authorized_commit="authorized"),
        ordered.OrderedGate.COMMIT,
        lambda _: (MagicMock(project_root=index.root), "python"),
        MagicMock(),
        documentation=verdict,
        candidate=candidate,
    )
    return actual


@pytest.mark.parametrize("paths", [(_DOC,), (_DOC, _SOURCE), (_SOURCE,)])
async def test_check_order_matches_worker(
    index: PreviewIndex, monkeypatch: pytest.MonkeyPatch, paths: tuple[str, ...]
) -> None:
    index.paths = paths
    result = await _preview(index)

    assert result.checks == _worker_order(index, monkeypatch)
    assert ("tests" in result.checks) == (_SOURCE in paths)
    assert "Reuse unverified" in result.text
    assert (
        "Full suite" in result.text
        if _SOURCE in paths
        else "Documentation only" in result.text
    )


async def test_missing_blob_match_uses_full_gate(
    index: PreviewIndex, monkeypatch: pytest.MonkeyPatch
) -> None:
    index.paths = (_DOC,)
    index.blob = b"# Different\n"

    result = await _preview(index)

    assert result.checks == _worker_order(index, monkeypatch)
    assert "tests" in result.checks


async def test_commit_freshness(
    index: PreviewIndex, monkeypatch: pytest.MonkeyPatch
) -> None:
    index.paths = (_DOC,)
    preview = await _preview(index)
    index.paths = (_SOURCE,)

    assert "tests" not in preview.checks
    assert "tests" in _worker_order(index, monkeypatch)
    assert (await _preview(index)).candidate != preview.candidate
    index.mutate = True
    with patch.object(subprocess, "run", index.git):
        failed = json.loads(await pipeline_handoff("preview", "commit"))
    assert failed["status"] == "unavailable" and "candidate changed" in failed["reason"]


async def test_empty_preparation_and_scope(index: PreviewIndex) -> None:
    empty = await _preview(index)
    assert "No candidate" in empty.text and not empty.side_effects_if_executed
    trace = run_workflow(
        Workflow.COMMIT,
        Call(phase="Preparation", prompt="Checkpoint first", reply={"ready": False}),
    )
    assert trace.phases == ["Preparation"] and not trace.outcome["success"]
    index.paths = (_DOC,)
    all_files = await _preview(index, scope="all")
    explicit = await _preview(index, scope="paths", paths=[_SOURCE])
    assert explicit.preparation_paths == [_SOURCE] and _SOURCE in explicit.text
    assert "All eligible changes" in all_files.text
    assert not all_files.checks and not explicit.checks


async def test_swift_runtime_only_and_fallback(index: PreviewIndex) -> None:
    (index.root / "pyproject.toml").unlink()
    _ = (index.root / "Package.swift").write_bytes(b"")
    index.paths = ("Package.swift",)
    fallback = await _preview(index)
    assert "project-configuration-or-root-input" in fallback.text

    index.paths = ("Tests/Suite/Example.swift",)
    conditional = await _preview(index)
    assert "Selected targets unknown" in conditional.text
    index.raw_mode = "160000"
    unsupported = await _preview(index)
    assert "input-or-dependency-discovery-failed" in unsupported.text

    (index.root / "Package.swift").unlink()
    (index.root / "Demo.xcodeproj").mkdir()
    xcode = await _preview(index)
    assert "unsupported-project-layout" in xcode.text
