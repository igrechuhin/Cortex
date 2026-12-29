"""Promote only after the next host initialize and an actual health reply."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from contextlib import ExitStack
from pathlib import Path
from typing import TypeVar

from cortex.experience.update_review import UpdateReason
from cortex.experience.workflow_identity import digest
from cortex.setup.plugin_inventory import file_digest

from .binding import policy_assets
from .prerequisites import verify_pending
from .scheduler import installation_lock, record_failure
from .source import git
from .state import Installation, Release

Connection = TypeVar("Connection")


def abandon(home: Path, state: Installation, reason: str) -> None:
    if state.pending is None and state.previous:
        state.active = state.previous
        state.previous = None
    state.pending = None
    state.trying = False
    record_failure(state, reason, time.time())
    state.save(home)


def select_launch(home: Path, state: Installation) -> Release:
    if state.trying:
        abandon(home, state, "interrupted launch")
    if state.pending and not (home / "paused").exists():
        state.trying = True
        state.save(home)
        return state.pending
    return state.active


def confirm_launch(home: Path, state: Installation, release: Release) -> None:
    if release == state.pending:
        if review := state.pending_review(release):
            verify_pending(home, state, release, git)
            if Installation.read(home) != state:
                raise ValueError("Installation changed")
            change = review.proposal.difference
            if change.reason == UpdateReason.HOST:
                assets = policy_assets(release.wheel.parent / "package")
                if digest(assets) != change.proposed:
                    raise ValueError("Host policy changed")
                state.policy_assets = assets
                state.policy = change.proposed
            state.review = None
        if (home / "paused").exists():
            raise ValueError("paused")
        state.previous = state.active
        state.active = release
        state.pending = None
        state.trying = False
        state.outcome = "verified connection"
        state.save(home)


def checked_wheel(release: Release) -> str:
    if file_digest(release.wheel) != release.checksum:
        raise ValueError("changed wheel")
    return release.wheel.as_uri()


async def open_release(
    home: Path,
    connect: Callable[[Release], Awaitable[Connection]],
    *,
    discard: Callable[[], Awaitable[None]] | None = None,
) -> Connection:
    with ExitStack() as locks:
        try:
            _ = locks.enter_context(installation_lock(home))
        except BlockingIOError:
            # AI: A running update never holds up the known-good server.
            return await connect(Installation.read(home).active)
        state = Installation.read(home)
        trial = select_launch(home, state)
        try:
            if trial == state.pending and state.pending_review(trial):
                await asyncio.to_thread(verify_pending, home, state, trial, git)
            result = await connect(trial)
            await asyncio.to_thread(
                confirm_launch, home, state.model_copy(deep=True), trial
            )
            return result
        except Exception:
            # AI: Close the rejected MCP transport in its owning task. No user
            # requests have been relayed, so only Initialize can be retried.
            if discard:
                await discard()
            if trial == state.active and state.pending is not None:
                raise
            abandon(home, state, "startup or compatibility failure")
            if state.active == trial:
                raise
            return await connect(state.active)
