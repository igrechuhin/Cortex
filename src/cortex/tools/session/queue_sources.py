"""Read bounded operator summaries without migrating stores or granting permissions."""

import sqlite3
import subprocess
from collections import Counter
from collections.abc import Iterator
from contextlib import closing
from enum import StrEnum
from pathlib import Path

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, computed_field

from cortex.core.operator_plan_holds import read_operator_plan_holds
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.runtime_state import RuntimeDatabase, runtime_database_location
from cortex.core.runtime_state_git import project_state_key, runtime_git
from cortex.core.snapshot_image import FileSnapshot, checked_path
from cortex.experience.decision_authority import (
    DecisionDigest,
    DecisionId,
    decision_time,
)
from cortex.experience.decision_evidence import DecisionRequest, ReviewManifest
from cortex.experience.decision_store import ReviewEvent, ReviewState, stored_decision
from cortex.experience.timeline_store import open_history
from cortex.experience.update_review import UpdateDifference
from cortex.experience.workflow_identity import digest
from cortex.refactoring.models import ApprovalFileData, ApprovalStatus
from cortex.tools.plans.reversible_archive_policy import read_archive_approvals
from cortex.tools.session.workflow_rerun import read_rerun_approvals

MAX_SOURCE_ITEMS = 512


class QueueSource(StrEnum):
    HOLD = "hold"
    ARCHIVE = "archive"
    REFACTORING = "refactoring"
    RERUN = "rerun"
    WORKFLOW = "workflow"


class NextAction(StrEnum):
    UPDATE = "check_managed_update"
    HOLD = "review_host_hold"
    ARCHIVE = "review_archive_policy"
    REFACTOR = "review_refactoring_request"
    RERUN = "review_rerun_policy"
    HOST = "request_operator_review"
    SUBMIT = "import_verified_answer"
    CONTINUE = "continue_workflow"
    CONSUME = "consume_decision"
    REPLACE = "replace_review"
    REFRESH = "refresh_decision"
    INSPECT = "inspect_history"


class QueueItem(BaseModel):
    """The only searchable fields are the explicitly projected public values."""

    model_config = ConfigDict(frozen=True, extra="forbid")
    project: DecisionDigest
    source: QueueSource
    item_id: DecisionDigest
    action: str = Field(min_length=1, max_length=128)
    scope: str = Field(min_length=1, max_length=512)
    state: str
    evidence: DecisionDigest
    next_action: NextAction
    expires_at: AwareDatetime | None = None
    round: int | None = None
    update: UpdateDifference | None = None
    required_action: str | None = None
    request_id: DecisionId | None = None
    pipeline: str | None = Field(default=None, max_length=128)
    run_id: str | None = Field(default=None, max_length=128)

    @computed_field
    @property
    def revision(self) -> str:
        return digest(self.model_dump(mode="json", exclude={"revision"}))


def _holds(root: Path) -> Iterator[QueueItem]:
    plans = get_cortex_path(root, CortexResourceType.PLANS)
    project = project_state_key(root)
    for path, reason in read_operator_plan_holds(report_errors=True).items():
        if Path(path).parent == plans and Path(path).suffix == ".md":
            yield QueueItem(
                project=project,
                source=QueueSource.HOLD,
                item_id=digest([project, QueueSource.HOLD, path]),
                action="hold",
                scope=Path(path).stem,
                state="held",
                evidence=digest([path, reason]),
                next_action=NextAction.HOLD,
            )


def _archives(root: Path) -> Iterator[QueueItem]:
    project = project_state_key(root)
    rows = [row for row in read_archive_approvals() if row.project_root == str(root)]
    identities = Counter(row.approval_id for row in rows)
    for row in rows:
        if identities[row.approval_id] != 1:
            raise ValueError("Ambiguous archive policy")
        yield QueueItem(
            project=project,
            source=QueueSource.ARCHIVE,
            item_id=digest([project, QueueSource.ARCHIVE, row.approval_id]),
            action=row.action.value,
            scope=row.plan_file_name,
            state="policy_entry",
            evidence=digest(row.model_dump(mode="json")),
            next_action=NextAction.ARCHIVE,
        )


def _reruns(root: Path) -> Iterator[QueueItem]:
    project = project_state_key(root)
    rows = [row for row in read_rerun_approvals() if row.project_root == str(root)]
    identities = Counter(row.approval_id for row in rows)
    for row in rows:
        if identities[row.approval_id] != 1 or row.expires_at.tzinfo is None:
            raise ValueError("Ambiguous rerun policy")
        expired = row.expires_at <= decision_time()
        yield QueueItem(
            project=project,
            source=QueueSource.RERUN,
            item_id=digest([project, QueueSource.RERUN, row.approval_id]),
            action="rerun",
            scope=row.scope,
            state="expired" if expired else "policy_entry",
            evidence=digest(row.model_dump(mode="json")),
            expires_at=row.expires_at,
            next_action=NextAction.RERUN,
        )


def _refactoring(root: Path) -> Iterator[QueueItem]:
    project = project_state_key(root)
    path = get_cortex_path(root, CortexResourceType.CORTEX_DIR) / "approvals.json"
    raw = FileSnapshot.from_path(checked_path(root, path.relative_to(root))).content
    if raw is None:
        return
    if len(raw) > 1024 * 1024:
        raise ValueError("Oversize approval store")
    rows = ApprovalFileData.model_validate_json(raw)
    for key, row in rows.approvals.items():
        if key != row.approval_id:
            raise ValueError("Inconsistent approval identity")
        if row.status == ApprovalStatus.PENDING:
            yield QueueItem(
                project=project,
                source=QueueSource.REFACTORING,
                item_id=digest([project, QueueSource.REFACTORING, key]),
                action="refactor",
                scope=row.suggestion_id,
                state=row.status.value,
                evidence=digest(row.model_dump(mode="json", exclude={"user_comment"})),
                next_action=NextAction.REFACTOR,
            )


def _next_review(state: str, bound: bool) -> NextAction:
    if state == ReviewState.PENDING:
        return NextAction.SUBMIT
    if state == ReviewState.ANSWERED:
        return NextAction.CONTINUE if bound else NextAction.CONSUME
    if state in ("expired", ReviewState.INVALIDATED):
        return NextAction.REPLACE if bound else NextAction.REFRESH
    return NextAction.INSPECT


def review_item(request: DecisionRequest, event: ReviewEvent) -> QueueItem:
    state: str = event.state
    expires = request.inputs.expires_at
    active = state in (ReviewState.PENDING, ReviewState.ANSWERED)
    if active and expires <= decision_time():
        state = "expired"
    action = _next_review(state, request.workflow_binding is not None)
    if request.update and action not in (NextAction.SUBMIT, NextAction.INSPECT):
        action = NextAction.UPDATE
    return QueueItem(
        project=request.project,
        source=QueueSource.WORKFLOW,
        item_id=digest([request.project, QueueSource.WORKFLOW, request.request_id]),
        action=request.subject.action,
        scope=request.subject.scope,
        state=state,
        evidence=request.fingerprint(),
        expires_at=expires,
        round=request.round,
        request_id=request.request_id,
        pipeline=request.pipeline,
        run_id=request.subject.run_id,
        next_action=action,
        update=request.update,
        required_action=request.update.required_action if request.update else None,
    )


def _reviews(root: Path) -> Iterator[QueueItem]:
    if not runtime_database_location(root, RuntimeDatabase.EXPERIENCE).exists():
        return
    with closing(open_history(root)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='decision_requests'"
        ).fetchone():
            return
        # AI: Filter old generations and sort open work before completed history.
        query = (
            "SELECT r.request_id FROM decision_requests r JOIN decision_events e "
            "ON e.sequence=(SELECT MAX(sequence) FROM decision_events "
            "WHERE request_id=r.request_id) WHERE generation = "
            "(SELECT MAX(generation) FROM decision_requests WHERE binding=r.binding) "
            "ORDER BY e.state='consumed',e.sequence DESC LIMIT ?"
        )
        for (key,) in db.execute(query, (MAX_SOURCE_ITEMS + 1,)):
            saved = stored_decision(db, key)
            if not saved or saved[0].project != project_state_key(root):
                raise ValueError("Unavailable review")
            yield review_item(*saved)


def review_is_current(root: Path, item: QueueItem) -> bool:
    """Inspect one subject without consuming a response or writing a Git tree."""
    if not item.request_id:
        return True
    with closing(open_history(root)) as db:
        saved = stored_decision(db, item.request_id)
    if (
        not saved
        or saved[0].fingerprint() != item.evidence
        or review_item(*saved).state != item.state
    ):
        return False
    return _current_materials(root, saved[0])


def _current_materials(root: Path, request: DecisionRequest) -> bool:
    manifest = request.manifest
    try:
        files = ReviewManifest.capture(
            root, request.inputs.model_copy(update={"candidate": None})
        )
        if files != manifest.model_copy(update={"commit": None, "staged_tree": None}):
            return False
        if manifest.commit:
            head = runtime_git(root, "rev-parse", "--verify", "HEAD^{commit}")
            if head.decode().strip() != manifest.commit:
                return False
        if manifest.staged_tree:
            _ = runtime_git(
                root,
                "diff-index",
                "--cached",
                "--quiet",
                "--no-ext-diff",
                manifest.staged_tree,
                "--",
            )
    except (OSError, ValueError, subprocess.SubprocessError):
        return False
    return True


class Inventory(BaseModel):
    items: list[QueueItem] = Field(default_factory=list[QueueItem])
    unavailable: list[QueueSource] = Field(default_factory=list[QueueSource])
    limited: list[QueueSource] = Field(default_factory=list[QueueSource])


def project_queue(root: Path) -> Inventory:
    inventory = Inventory()
    for source, collect in (
        (QueueSource.HOLD, _holds),
        (QueueSource.ARCHIVE, _archives),
        (QueueSource.RERUN, _reruns),
        (QueueSource.REFACTORING, _refactoring),
        (QueueSource.WORKFLOW, _reviews),
    ):
        try:
            for index, item in enumerate(collect(root)):
                if index == MAX_SOURCE_ITEMS:
                    inventory.limited.append(source)
                    break
                inventory.items.append(item)
        except FileNotFoundError:
            continue
        except (OSError, sqlite3.Error, ValueError):
            inventory.unavailable.append(source)
    return inventory
