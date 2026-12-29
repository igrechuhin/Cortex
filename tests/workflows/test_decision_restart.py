"""Reopen the same redacted decision in two independent local MCP servers."""

import json
from pathlib import Path

import pytest
from mcp import ClientSession

from tests.helpers.runtime_protocol import call_runtime, connect_runtime

_SUBJECT = {
    "run_id": "example",
    "step_id": "review",
    "attempt_id": "first",
    "action": "review",
    "scope": "release",
}
_SENTINEL = "private material sentinel"


async def _call_decision(
    session: ClientSession, command: str, **data: object
) -> dict[str, object]:
    return await call_runtime(
        session,
        "pipeline_handoff",
        operation="decision",
        pipeline="implement",
        data={"command": command, "subject": _SUBJECT, **data},
    )


def _decision_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path.resolve() / "project"
    root.mkdir()
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    _ = (root / "pyproject.toml").write_text("# Inert test project")
    _ = (root / "plan").write_text(_SENTINEL)
    return root


@pytest.mark.integration
@pytest.mark.timeout(90)
async def test_decision_restart(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = _decision_workspace(tmp_path, monkeypatch)
    inputs = {
        "plan": "plan",
        "materials": ["missing"],
        "expires_at": "2099-01-01T00:00:00Z",
    }
    async with connect_runtime(root, "decision-before") as session:
        before = await _call_decision(session, "create", inputs=inputs)
        key = str(before["request_id"])
        _ = (root / "cortex-operator-decisions.json").write_text(json.dumps([before]))

    async with connect_runtime(root, "decision-after") as session:
        after = await _call_decision(session, "status", request_id=key)
        rejected = await _call_decision(session, "submit", request_id=key)
        forged = await _call_decision(
            session, "submit", request_id=key, feedback=_SENTINEL
        )
        timeline = await call_runtime(
            session, "pipeline_handoff", operation="timeline", pipeline="implement"
        )
        diagnostics = await call_runtime(
            session, "pipeline_handoff", operation="diagnose"
        )

    assert before == after and after["state"] == "pending"
    assert rejected["error"] == "unverified_answer" and forged["status"] == "error"
    assert _SENTINEL not in str(
        [before, after, rejected, forged, timeline, diagnostics]
    )
