"""Shared helpers for pipeline_handoff tool tests."""

from pathlib import Path
from unittest.mock import AsyncMock

import pytest


def patch_pipeline_handoff_project_root(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(
        "cortex.tools.session.pipeline_handoff.get_or_resolve_project_root",
        AsyncMock(return_value=str(tmp_path)),
    )


def seed_recoverable_selection(root: Path, owner: str) -> None:
    """Supply the run evidence now required before a dead owner can be adopted."""
    from cortex.tools.session.pipeline_handoff_io import op_write_result

    with pytest.MonkeyPatch.context() as scope:
        scope.setenv("CORTEX_PIPELINE_SESSION_ID", owner)
        _ = op_write_result(
            root, "implement", "select", '{"status":"passed","selected_step":"example"}'
        )
