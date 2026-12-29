"""Pipeline and phase token validation for pipeline_handoff."""

from __future__ import annotations

import json
import re

from cortex.core.models import OperationStatus
from cortex.experience.update_review import UPDATE_PIPELINE

from .phase_contracts import RESULT_MODELS

_SAFE_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]+$")

# Allowlisted names only — derived from Synapse prompts and orchestrators.
_VALID_PIPELINES = frozenset({*RESULT_MODELS, "default"})
_VALID_PHASES = frozenset(
    phase for phases in RESULT_MODELS.values() for phase in phases
) | {"gate_feedback", "gate_iterations"}


def validate_pipeline(pipeline: str, *, decision: bool = False) -> str | None:
    """Validate pipeline token shape and allowlist before any path use."""

    if not pipeline or not _SAFE_TOKEN_RE.fullmatch(pipeline):
        return json.dumps(
            {
                "status": OperationStatus.ERROR.value,
                "error": "Invalid pipeline token. Allowed characters: A-Za-z0-9_-",
            },
            indent=2,
        )
    # AI: Only decisions may address the installer's protected review namespace.
    if decision and pipeline == UPDATE_PIPELINE:
        return None
    if pipeline not in _VALID_PIPELINES:
        allowed = ", ".join(sorted(_VALID_PIPELINES))
        return json.dumps(
            {
                "status": OperationStatus.ERROR.value,
                "error": (f"Unknown pipeline '{pipeline}'. Allowed values: {allowed}."),
            },
            indent=2,
        )
    return None


def validate_phase(phase: str) -> str | None:
    """Validate phase token shape and allowlist before any path use."""

    if not phase or not _SAFE_TOKEN_RE.fullmatch(phase):
        return json.dumps(
            {
                "status": OperationStatus.ERROR.value,
                "error": "Invalid phase token. Allowed characters: A-Za-z0-9_-",
            },
            indent=2,
        )
    if phase not in _VALID_PHASES:
        allowed = ", ".join(sorted(_VALID_PHASES))
        return json.dumps(
            {
                "status": OperationStatus.ERROR.value,
                "error": f"Unknown phase '{phase}'. Allowed values: {allowed}.",
            },
            indent=2,
        )
    return None
