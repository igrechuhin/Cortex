"""Bounded Git operations on the explicitly enrolled main checkout."""

# cspell:ignore refmap ASKPASS fsmonitor

import os
import re
import subprocess
from collections.abc import Callable
from pathlib import Path

from .state import Proposal

_GIT_OPTIONS = (
    "-c",
    "core.fsmonitor=false",
    "-c",
    "core.hooksPath=/dev/null",
    "-c",
    "credential.helper=",
    "-c",
    "http.followRedirects=false",
)
REMOTE = "https://github.com/igrechuhin/Cortex"
MAIN = "refs/heads/main"
type Git = Callable[[Path, tuple[str, ...]], str]


class Deferred(RuntimeError):
    """A fixed, non-sensitive status message suitable for durable diagnostics."""


class ReviewRequired(Deferred):
    def __init__(self, reason: str, proposal: Proposal) -> None:
        super().__init__(reason)
        self.proposal = proposal


def git(root: Path, arguments: tuple[str, ...]) -> str:
    environment = {
        key: value for key, value in os.environ.items() if not key.startswith("GIT_")
    }
    environment.update(
        GIT_OPTIONAL_LOCKS="0",
        GIT_TERMINAL_PROMPT="0",
        GIT_ALLOW_PROTOCOL="https",
        GIT_ASKPASS="/usr/bin/false",
    )
    try:
        return subprocess.check_output(
            ["git", *_GIT_OPTIONS, *arguments],
            cwd=root,
            env=environment,
            timeout=15,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            text=True,
        ).rstrip("\n")
    except subprocess.TimeoutExpired as error:
        raise Deferred("Git timeout") from error
    except (OSError, subprocess.CalledProcessError) as error:
        raise Deferred("Git operation failed: " + arguments[0]) from error


def check_source(source: Path, run: Git) -> None:
    if not (source / ".git").is_dir() or source.resolve() != source:
        raise Deferred("expected an existing main checkout")
    if run(source, ("rev-parse", "--show-toplevel")) != str(source):
        raise Deferred("checkout root changed")
    if run(source, ("remote", "get-url", "--all", "origin")) not in {
        REMOTE,
        REMOTE + ".git",
    }:
        raise Deferred("unexpected origin")
    if run(source, ("symbolic-ref", "-q", "HEAD")) != MAIN:
        raise Deferred("expected branch main")


def remote_revision(source: Path, run: Git) -> str:
    check_source(source, run)
    line = run(source, ("ls-remote", "--refs", "origin", MAIN))
    revision, _, name = line.partition("\t")
    if name != MAIN or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise Deferred("missing or ambiguous main ref")
    return revision


def fetch_main(source: Path, run: Git) -> str:
    # AI: Avoid changing remote tracking branches or another user's FETCH_HEAD.
    revision = remote_revision(source, run)
    _ = run(
        source,
        (
            "fetch",
            "--no-tags",
            "--no-recurse-submodules",
            "--no-write-fetch-head",
            "--refmap=",
            "origin",
            MAIN,
        ),
    )
    if remote_revision(source, run) != revision:
        raise Deferred("main moved during fetch")
    if run(source, ("rev-parse", "--verify", revision + "^{commit}")) != revision:
        raise Deferred("fetched commit unavailable")
    return revision
