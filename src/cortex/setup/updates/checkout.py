"""Recheck the user's main branch and pinned submodule before each transition."""

# cspell:ignore autostash sequencer

import asyncio
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.experience.update_review import UpdateDifference, UpdateReason
from cortex.tools.execution.pre_commit_workspace import WorkspaceBusy, workspace_lease
from cortex.tools.session.task_locking_helpers import load_locks_registry

from .source import Deferred, Git, ReviewRequired, check_source, remote_revision
from .state import Installation, Proposal

_HEAD = ("rev-parse", "--verify", "HEAD")
_STATUS = (
    "status",
    "--porcelain=v1",
    "-z",
    "--untracked-files=all",
    "--ignore-submodules=none",
)
_BUSY = (
    "index.lock",
    "HEAD.lock",
    "MERGE_HEAD",
    "CHERRY_PICK_HEAD",
    "REVERT_HEAD",
    "rebase-merge",
    "rebase-apply",
    "sequencer",
    "BISECT_START",
    "refs/heads/main.lock",
)


def check_idle(source: Path) -> None:
    if any((source / ".git" / marker).exists() for marker in _BUSY):
        raise Deferred("checkout busy")
    locks = asyncio.run(load_locks_registry(source))
    if any(
        datetime.fromisoformat(lock.expires_at) >= datetime.now(UTC)
        for lock in locks.values()
    ):
        raise Deferred("active Cortex task")


def require_clean(source: Path, run: Git) -> None:
    status = run(source, _STATUS)
    if status.startswith("??"):
        raise Deferred("untracked files")
    if status and status[0] != " ":
        raise Deferred("staged changes")
    if status:
        raise Deferred("working tree edits")


def pinned_source(source: Path, expected: str, run: Git) -> str:
    check_source(source, run)
    check_idle(source)
    if run(source, _HEAD) != expected:
        raise Deferred("local HEAD changed")
    synapse = get_cortex_path(source, CortexResourceType.SYNAPSE)
    name = synapse.relative_to(source).as_posix()
    pin = run(source, ("rev-parse", "--verify", "HEAD:" + name))
    if (
        not synapse.is_dir()
        or synapse.resolve() != synapse
        or run(synapse, _HEAD) != pin
        or run(synapse, _STATUS)
    ):
        raise Deferred("unsafe Synapse submodule")
    require_clean(source, run)
    return pin


def target_pin(source: Path, target: str, run: Git) -> str:
    path = get_cortex_path(source, CortexResourceType.SYNAPSE).relative_to(source)
    return run(source, ("rev-parse", "--verify", target + ":" + path.as_posix()))


def _advance(source: Path, head: str, target: str, run: Git) -> None:
    pin = pinned_source(source, head, run)
    proposed = target_pin(source, target, run)
    base = run(source, ("merge-base", head, target))
    if base == target:
        raise Deferred("local commits ahead")
    if base != head:
        raise Deferred("diverged main")
    if remote_revision(source, run) != target:
        raise Deferred("main moved before fast-forward")
    if pinned_source(source, head, run) != pin:
        raise Deferred("Synapse changed")
    if proposed != pin:
        change = UpdateDifference(
            reason=UpdateReason.PIN,
            target=target,
            checkout=head,
            pin=proposed,
            previous=pin,
            proposed=proposed,
            affected=("claude/synapse", "codex/synapse"),
        )
        raise ReviewRequired(
            "Synapse pin changed: review required", Proposal(difference=change)
        )
    _merge_main(source, target, run)


def _merge_main(source: Path, target: str, run: Git) -> None:
    # AI: Even an ignored user file must not be replaced by a tracked addition.
    _ = run(
        source,
        (
            "-c",
            "submodule.recurse=false",
            "merge",
            "--ff-only",
            "--no-autostash",
            "--no-overwrite-ignore",
            "--no-edit",
            target,
        ),
    )


def advance_source(state: Installation, target: str, run: Git) -> None:
    source = state.source
    head = state.checked_out
    if not head:
        raise Deferred("unknown checkout revision")
    check_idle(source)
    try:
        with workspace_lease(source, uuid4().hex[:12]):
            if head != target:
                _advance(source, head, target, run)
            _ = pinned_source(source, target, run)
            state.checked_out = target
    except WorkspaceBusy as error:
        raise Deferred("checkout occupied by quality worker") from error
