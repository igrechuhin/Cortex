"""One detached check at a time. Never wait for Git on host initialization."""

import fcntl
import os
import sqlite3
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from zipfile import BadZipFile

from cortex.setup.plugin_inventory import file_digest

from .binding import policy_digest
from .checkout import target_pin
from .prerequisites import check_authority, verify_pending
from .review import poll_review, request_update, retire_review
from .source import Deferred, Git, ReviewRequired, fetch_main, git, remote_revision
from .state import Installation, ReviewCheckpoint

type Update = Callable[[Installation, str, Git], None]


@contextmanager
def installation_lock(home: Path) -> Iterator[None]:
    with (home / "update.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def record_failure(state: Installation, reason: str, now: float) -> None:
    state.failures = min(8, state.failures + 1)
    state.retry_at = now + min(3600, 60 * (2 ** (state.failures - 1)))
    state.outcome = reason


def _due(home: Path, state: Installation, now: float) -> bool:
    return (
        not (home / "paused").exists()
        and state.pending is None
        and (state.retry_at <= now or state.retry_at > now + 3600)
    )


def _retained(state: Installation, review: ReviewCheckpoint, run: Git) -> bool:
    change = review.proposal.difference
    if remote_revision(state.source, run) != change.target:
        return False
    if target_pin(state.source, change.target, run) != change.pin:
        return False
    release = review.proposal.candidate
    if not release:
        return True
    try:
        return (
            file_digest(release.wheel) == release.checksum
            and policy_digest(release.wheel.parent / "package") == change.proposed
            and policy_digest(release.wheel.parent / "managed") == change.managed_policy
        )
    except (OSError, ValueError, BadZipFile):
        return False


def _approved(
    home: Path, state: Installation, review: ReviewCheckpoint, run: Git, update: Update
) -> None:
    try:
        check_authority(home, state, review, run)
    except PermissionError:
        state.outcome = "waiting for independent host prerequisites"
        return
    if not review.proposal.candidate:
        # AI: The independently aligned pin can now pass through normal assembly.
        # Another host policy difference requires a separate decision.
        update(state, review.proposal.difference.target, run)
    else:
        state.pending = review.proposal.candidate
    if not state.pending:
        raise ValueError("No reviewed release")
    try:
        verify_pending(home, state, state.pending, run)
    except Exception:
        state.pending = None
        raise
    state.outcome = "awaiting new connection"


def _refresh(home: Path, state: Installation, run: Git, update: Update) -> None:
    review = state.review
    if review:
        # AI: While the reviewed subject is stable only observe the remote ref.
        if _retained(state, review, run):
            state.checked_out = run(state.source, ("rev-parse", "--verify", "HEAD"))
            if poll_review(home, state, review):
                _approved(home, state, review, run, update)
            return
        retire_review(home, state, review)
    revision = fetch_main(state.source, run)
    state.available = revision
    state.checked_out = run(state.source, ("rev-parse", "--verify", "HEAD"))
    if state.active.revision != revision:
        update(state, revision, run)
    else:
        state.outcome = "current"


def _wait_for_review(
    home: Path, state: Installation, review: ReviewRequired, now: float
) -> None:
    try:
        request_update(home, state, review.proposal)
        state.retry_at = now + 900
        state.outcome = str(review)
    except (OSError, ValueError, sqlite3.Error):
        record_failure(state, "review unavailable", now)


def run_update(
    home: Path, update: Update, run: Git = git, clock: Callable[[], float] = time.time
) -> None:
    try:
        with installation_lock(home):
            state = Installation.read(home)
            if not _due(home, state, clock()):
                return
            try:
                _refresh(home, state, run, update)
                if (home / "paused").exists():
                    state.pending = None
                    raise Deferred("paused")
                state.failures = 0
                state.retry_at = clock() + 900
            except ReviewRequired as review:
                _wait_for_review(home, state, review, clock())
            except Deferred as error:
                record_failure(state, str(error), clock())
            except (
                OSError,
                ValueError,
                sqlite3.Error,
                subprocess.SubprocessError,
                BadZipFile,
            ):
                record_failure(state, "update failed", clock())
            state.save(home)
    except BlockingIOError:
        return


def trigger_check(home: Path) -> None:
    if not _due(home, Installation.read(home), time.time()):
        return
    # AI: No inherited project directory, Git overrides, stdin or MCP pipes.
    env = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    env.update(UV_NO_CONFIG="1", CORTEX_SKIP_SYNAPSE_UPDATE="1", PYTHONPATH="")
    try:
        _ = subprocess.Popen(
            [
                sys.executable,
                "-I",
                "-m",
                "cortex.setup.updates",
                "--home",
                str(home),
                "check",
            ],
            cwd=home,
            start_new_session=True,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except OSError:
        print("Cortex check could not start", file=sys.stderr)
