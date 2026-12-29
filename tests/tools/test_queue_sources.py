"""Only explicit, bounded review fields leave the project adapter."""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from cortex.core import operator_plan_holds
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.experience import decision_evidence
from cortex.experience.decision_evidence import (
    Candidate,
    DecisionRequest,
    DecisionSubject,
    ReviewInputs,
)
from cortex.experience.decision_store import decision_transaction, save_decision
from cortex.tools.plans import reversible_archive_policy
from cortex.tools.session import queue_sources as sources
from cortex.tools.session import workflow_rerun

_PRIVATE = "hidden comment sentinel"


def _policy(root: Path) -> dict[str, bytes]:
    archive = {
        "project_root": str(root),
        "plan_file_name": "example.md",
        "action": "archive",
        "category": "Reference",
        "approval_id": "a" * 32,
        "expected_sha256": "f" * 64,
        "expected_roadmap_sha256": "e" * 64,
        "expected_history_sha256": None,
        "reason": _PRIVATE,
    }
    rerun = {
        "project_root": str(root),
        "pipeline": "implement",
        "run_id": "f" * 32,
        "scope": "rerun-scope",
        "approval_id": "fixture",
        "expires_at": "2099-01-01T00:00:00Z",
    }
    plans = get_cortex_path(root, CortexResourceType.PLANS)
    return {
        "cortex-plan-archive-approvals.json": json.dumps([archive]).encode(),
        "cortex-plan-holds.json": json.dumps(
            {str(plans / "one.md"): _PRIVATE}
        ).encode(),
        "cortex-workflow-reruns.json": json.dumps([rerun]).encode(),
    }


@pytest.fixture
def project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path.resolve() / "project"
    root.mkdir()
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    policy = _policy(root)

    def read(path: Path) -> bytes:
        return policy[path.name]

    for module in (operator_plan_holds, reversible_archive_policy, workflow_rerun):
        monkeypatch.setattr(module, "read_administrator_policy", read)
    return root


def _write_suggestion(root: Path, approval_id: str) -> Path:
    path = get_cortex_path(root, CortexResourceType.CORTEX_DIR) / "approvals.json"
    path.parent.mkdir(exist_ok=True)
    entry = {
        "approval_id": approval_id,
        "suggestion_id": "extract",
        "suggestion_type": "split",
        "status": "pending",
        "created_at": "2026-01-01",
        "user_comment": _PRIVATE,
    }
    _ = path.write_text(json.dumps({"last_updated": "", "approvals": {"id": entry}}))
    return path


def _request(root: Path) -> DecisionRequest:
    subject = DecisionSubject(
        run_id="demo", step_id="one", attempt_id="two", action="review", scope="demo"
    )
    inputs = ReviewInputs(expires_at=datetime(2099, 1, 1, tzinfo=UTC))
    request = DecisionRequest.capture(root, "implement", subject, inputs)
    with decision_transaction(root) as db:
        save_decision(db, request)
    return request


def test_five_authorities_are_projected_once(project: Path) -> None:
    path = _write_suggestion(project, "id")
    before = path.read_bytes()
    request = _request(project)

    view = sources.project_queue(project)

    assert {item.source for item in view.items} == set(sources.QueueSource)
    assert len({item.item_id for item in view.items}) == len(view.items) == 5
    assert all(
        item.revision and item.evidence and item.next_action for item in view.items
    )
    workflow = view.items[-1]
    assert workflow.round == 1 and workflow.evidence == request.fingerprint()
    assert workflow.next_action == sources.NextAction.SUBMIT
    assert sources.review_is_current(project, view.items[0])
    assert _PRIVATE not in view.model_dump_json()
    assert path.read_bytes() == before and sources.project_queue(project) == view
    assert not sources.project_queue(project.parent).items


@pytest.mark.parametrize("source", ["corrupt", "link", "oversize", "mismatch"])
def test_incomplete_sources(project: Path, source: str) -> None:
    path = _write_suggestion(project, "wrong")
    if source == "corrupt":
        _ = path.write_bytes(b"bad")
    if source == "link":
        _ = path.rename(path.with_suffix(".old"))
        path.symlink_to(path.with_suffix(".old"))
    if source == "oversize":
        _ = path.write_bytes(b" " * (1024 * 1024 + 1))

    view = sources.project_queue(project)

    assert view.unavailable == ["refactoring"]
    assert len(view.items) == 3


def test_unavailable_and_bounded_policies(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unreadable(_path: Path) -> bytes:
        raise PermissionError

    monkeypatch.setattr(operator_plan_holds, "read_administrator_policy", unreadable)
    monkeypatch.setattr(sources, "MAX_SOURCE_ITEMS", 0)

    view = sources.project_queue(project)

    assert view.unavailable == ["hold"]
    assert view.limited == ["archive", "rerun"]
    assert not view.items


@pytest.mark.parametrize("change", ["head", "index", "file", "none"])
def test_inspection_rechecks_without_writing_git(
    project: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    def capture(_root: Path, *args: str) -> bytes:
        return b"a" * 40 if args[0] == "rev-parse" else b"b" * 40

    def inspect(_root: Path, *args: str) -> bytes:
        assert args[0] in ("rev-parse", "diff-index")
        if args[0] == "diff-index" and change == "index":
            raise OSError
        return b"d" * 40 if change == "head" else b"a" * 40

    monkeypatch.setattr(decision_evidence, "runtime_git", capture)
    monkeypatch.setattr(sources, "runtime_git", inspect)
    subject = _request(project).subject
    inputs = ReviewInputs(
        expires_at=datetime(2099, 1, 1, tzinfo=UTC),
        materials=("file",),
        candidate=Candidate.STAGED,
    )
    request = DecisionRequest.capture(project, "commit", subject, inputs)
    with decision_transaction(project) as db:
        save_decision(db, request)
    item = sources.project_queue(project).items[-2]
    if change == "file":
        _ = (project / "file").write_text("changed")

    assert item.pipeline == "commit"
    assert sources.review_is_current(project, item) == (change == "none")


def test_ambiguous_policies_are_unavailable(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policies = _policy(project)

    def duplicate(path: Path) -> bytes:
        raw = policies[path.name]
        return raw[:-1] + b"," + raw[1:]

    monkeypatch.setattr(
        reversible_archive_policy, "read_administrator_policy", duplicate
    )
    monkeypatch.setattr(workflow_rerun, "read_administrator_policy", duplicate)

    assert sources.project_queue(project).unavailable == ["archive", "rerun"]


def test_expiry_has_no_import_action(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ = _request(project)
    monkeypatch.setattr(
        sources, "decision_time", lambda: datetime(2100, 1, 1, tzinfo=UTC)
    )

    item = sources.project_queue(project).items[-1]

    assert item.state == "expired" and item.next_action == sources.NextAction.REFRESH
