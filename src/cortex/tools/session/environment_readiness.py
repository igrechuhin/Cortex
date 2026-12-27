"""Readiness entry point, called before session resolution or usage tracking."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from cortex.core import project_root_resolver
from cortex.core.usage_context import get_current_project_root
from cortex.managers.initialization import get_project_root_from_cwd

from .readiness import Readiness
from .readiness_capabilities import Capabilities
from .readiness_identity import identities
from .readiness_quality import quality
from .runtime_capabilities import RuntimeEvidence, runtime_evidence

_MAX_RESPONSE_BYTES = 16384


class _RuntimeReadiness(Readiness):
    runtime: RuntimeEvidence


def _report(root: Path, inventory: Capabilities) -> str:
    results = [*identities(root), *inventory.findings(), *quality(root)]
    raw = _RuntimeReadiness(
        findings=results, runtime=runtime_evidence(inventory)
    ).model_dump_json()
    if len(raw.encode()) > _MAX_RESPONSE_BYTES:
        raise ValueError("Diagnostic response too large")
    return raw


async def diagnose() -> str:
    """Use the attached workspace and local inventory, without requesting client roots."""
    try:
        # AI: server installation metadata can belong to a different project.
        # Never ask the client for roots or fall back to the installation tree.
        root = (
            get_current_project_root()
            or project_root_resolver.cached_root
            or await asyncio.to_thread(get_project_root_from_cwd)
        )
        inventory = await Capabilities.inspect()
        return await asyncio.to_thread(_report, root, inventory)
    except (OSError, ValueError, RuntimeError, OverflowError):
        # AI: diagnostic exceptions can contain source text, paths and user values.
        return json.dumps(
            {
                "status": "unknown",
                "findings": [],
                "text": "Unable to inspect local metadata. Check the workspace and permissions.",
            }
        )
