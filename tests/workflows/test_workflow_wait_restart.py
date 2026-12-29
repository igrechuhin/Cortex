"""Parent and child waits share one durable transition across server processes."""

import json
from pathlib import Path
from typing import cast

import pytest
from mcp import ClientSession

from tests.helpers.runtime_protocol import call_runtime, connect_runtime


async def handoff(
    session: ClientSession,
    operation: str,
    pipeline: str = "implement",
    **fields: object,
) -> dict[str, object]:
    return await call_runtime(
        session, "pipeline_handoff", operation=operation, pipeline=pipeline, **fields
    )


async def _nested(session: ClientSession) -> dict[str, object]:
    parent = await handoff(session, "init", "analyze")
    data = {"status": "passed", "sessions_analyzed": 1, "calls_analyzed": 3}
    result = await handoff(session, "write", "analyze", phase="context", data=data)
    assert result["status"] == "ok", result
    child = await handoff(session, "init")
    result = await handoff(
        session,
        "write",
        phase="select",
        data={"status": "passed", "selected_step": "demo"},
    )
    assert result["status"] == "ok", result
    return {
        "command": "wait",
        "run_id": child["run_id"],
        "action": "review",
        "scope": "demo",
        "inputs": {"expires_at": "2099-01-01T00:00:00Z"},
        "approve_phase": "review",
        "revision_phase": "code",
        "parent_run_id": parent["run_id"],
        "parent_phase": "session",
    }


def _server(root: Path, gate: dict[str, object]) -> list[str]:
    # AI: This process alone imports a fixed synthetic host attestation. No grant file exists.
    attestation = {
        "project_root": str(root),
        "request_id": gate["request_id"],
        "request_digest": gate["request_digest"],
        "responder": "fixture",
        "kind": "system",
        "verdict": "approve",
        "expires_at": "2099-01-01T00:00:00Z",
    }
    raw = json.dumps([attestation]).encode()
    return [
        "-c",
        (
            "import runpy\n"
            "from cortex.experience import decision_authority\n"
            f"decision_authority.read_administrator_policy = lambda path: {raw!r}\n"
            "runpy.run_module('cortex.main', run_name='__main__')\n"
        ),
    ]


async def _observe(
    session: ClientSession, request: dict[str, object], expected: str
) -> None:
    for pipeline, field in (("implement", "run_id"), ("analyze", "parent_run_id")):
        target = {"run_id": request[field]}
        first = await handoff(session, "inspect", pipeline, data=target)
        assert first["recovery_state"] == expected, first
        if expected == "waiting_for_decision":
            assert first == await handoff(session, "inspect", pipeline, data=target)
            resumed = await handoff(session, "resume", pipeline, data=target)
            assert (
                not resumed["resumable"] and resumed["run_id"] == request[field]
            ), resumed


@pytest.mark.integration
@pytest.mark.timeout(150)
async def test_workflow_wait_across_nested_restarts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path.resolve() / "nested"
    root.mkdir()
    _ = (root / "pyproject.toml").write_text("# Inert review fixture")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    async with connect_runtime(root, "original") as session:
        request = await _nested(session)
        first = await handoff(session, "decision", data=request)
        assert first["status"] == "ok", first

    async with connect_runtime(
        root, "review", server_args=_server(root, first)
    ) as session:
        await _observe(session, request, "waiting_for_decision")
        submitted = await handoff(
            session,
            "decision",
            data={
                "command": "submit",
                "request_id": first["request_id"],
                "subject": first["subject"],
            },
        )
        assert submitted.get("state") == "answered", submitted

    await _dispatch(root, first, request)


async def _dispatch(
    root: Path, first: dict[str, object], request: dict[str, object]
) -> None:
    async with connect_runtime(
        root, "continuation", server_args=_server(root, first)
    ) as session:
        command = {
            "command": "continue",
            "run_id": request["run_id"],
            "request_id": first["request_id"],
        }
        first_effect = await handoff(session, "decision", data=command)
        assert first_effect.get("dispatched"), first_effect
        await _observe(session, request, "pending")
        assert not (await handoff(session, "decision", data=command))["dispatched"]
        await _publish_once(session)


async def _publish_once(session: ClientSession) -> None:
    parent = {"status": "passed", "patterns_found": 2, "recommendations": 1}
    child = {"status": "passed", "review_outcome": "no_gaps"}
    for pipeline, phase, data in (
        ("implement", "review", child),
        ("analyze", "session", parent),
    ):
        saved = await handoff(session, "write", pipeline, phase=phase, data=data)
        assert saved["status"] == "ok", saved
        duplicate = await handoff(session, "write", pipeline, phase=phase, data=data)
        assert duplicate["status"] != "ok"
        events = await handoff(session, "read_log", pipeline)
        assert len(cast(list[object], events["entries"])) == 2
