"""Canonical phase lifecycle shared by handoff, workflow tools and recording."""

from enum import StrEnum


class PhaseStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


SUCCESS_ALIASES = frozenset(
    {"completed", "complete", "passed", "pass", "ok", "success"}
)
FAILURE_ALIASES = frozenset(
    {"failed", "error", "blocked", "quality_gate_failed", "tests_failing"}
)


def phase_outcome(value: object) -> PhaseStatus:
    """Recognize explicit result states only. Pending denotes a task without a result."""
    if isinstance(value, str):
        normalized = value.lower()
        if normalized in SUCCESS_ALIASES:
            return PhaseStatus.COMPLETED
        if normalized in FAILURE_ALIASES:
            return PhaseStatus.FAILED
        if normalized == PhaseStatus.RUNNING:
            return PhaseStatus.RUNNING
    raise ValueError("Missing or invalid phase status")
