"""Read explicit plan holds from the host administrator's policy file."""

import logging
import os
import stat
from pathlib import Path

from pydantic import TypeAdapter

_POLICY = Path("/etc/cortex-plan-holds.json")
_MAX_BYTES = 256 * 1024
_HOLD_MAP = TypeAdapter(dict[str, str])
logger = logging.getLogger(__name__)


def _administrator_owned(info: os.stat_result) -> bool:
    return info.st_uid == 0 and not info.st_mode & (stat.S_IWGRP | stat.S_IWOTH)


def read_administrator_policy(path: Path) -> bytes:
    """Read a bounded policy through the protected host filesystem boundary."""
    # AI: Resolve the system /etc alias (for example on macOS), then trust
    # only administrator-owned ancestors and a regular, non-symlink file.
    if os.geteuid() == 0:  # cspell:ignore geteuid
        raise PermissionError(
            "Policy verification requires an unprivileged Cortex server"
        )
    parent = path.parent.resolve(strict=True)
    for directory in (parent, *parent.parents):
        if not _administrator_owned(directory.stat()) or os.access(directory, os.W_OK):
            raise PermissionError(f"Untrusted approval directory: {directory}")
    fd = os.open(parent / path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as policy:
        info = os.fstat(policy.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or not _administrator_owned(info)
            or os.access(parent / path.name, os.W_OK)
        ):
            raise PermissionError("Policy must be a protected root-owned file")
        raw = policy.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError("Administrator policy is too large")
    return raw


def _read_policy(path: Path) -> bytes:
    return read_administrator_policy(path)


def read_operator_plan_holds(*, report_errors: bool = False) -> dict[str, str]:
    """Return exact absolute plan-path approvals with nonempty reasons."""
    try:
        raw = _read_policy(_POLICY)
        if len(raw) > _MAX_BYTES:
            raise ValueError("Plan hold policy is too large")
        holds = _HOLD_MAP.validate_json(raw, strict=True)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        if report_errors:
            raise
        logger.warning("Ignoring unverified plan hold policy: %s", exc)
        return {}
    return {path: reason.strip() for path, reason in holds.items() if reason.strip()}
