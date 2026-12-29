"""Optional output must never decide whether work is successful or repeated."""

import asyncio
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from cortex.core.phase_outcomes import PhaseStatus
from cortex.core.progress_types import PipelineProgress, QualityGateProgress
from cortex.tools.execution import pre_commit_zero_arg_tools as gate
from cortex.tools.execution.pre_commit_tools_run_helpers import (
    execute_all_checks,
    make_phase_progress_callback,
)
from cortex.tools.logging import instrumentation
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from tests.tools.pipeline_handoff_test_support import (
    patch_pipeline_handoff_project_root,
)


@pytest.fixture(autouse=True)
def isolate_progress(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    patch_pipeline_handoff_project_root(monkeypatch, tmp_path)
    monkeypatch.setattr("cortex.core.mcp_stability_usage.get_current_managers", dict)
    monkeypatch.setattr("cortex.core.context_logging._DELIVERY_SECONDS", 0.02)
    monkeypatch.setattr(instrumentation, "get_agent_log_context", lambda: (None,) * 3)


async def _stalled_client(*args: object, **kwargs: object) -> None:
    _ = await asyncio.Event().wait()


def _notification_client(mode: str) -> AsyncMock | None:
    if mode == "absent":
        return None
    client = AsyncMock()
    if mode == "slow":
        client.log.side_effect = client.report_progress.side_effect = _stalled_client
    if mode == "failed":
        client.log.side_effect = client.report_progress.side_effect = ValueError(
            "private-value"
        )
    if mode == "disconnected":
        client.log.side_effect = client.report_progress.side_effect = BrokenPipeError()
    return client


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["absent", "ok", "slow", "failed", "disconnected"])
@pytest.mark.parametrize("passed", [True, False])
async def test_delivery_preserves_one_durable_decision(mode: str, passed: bool) -> None:
    client = _notification_client(mode)
    status = "passed" if passed else "failed"
    expected = PhaseStatus.COMPLETED if passed else PhaseStatus.FAILED
    body = {"status": status, "selected_step": "private-value"}

    result = await pipeline_handoff(
        operation="write", pipeline="implement", phase="select", data=body, ctx=client
    )
    state = await pipeline_handoff(operation="read", pipeline="implement")
    history = await pipeline_handoff(operation="read_log", pipeline="implement")

    # BELIEF: The manifest and event log describe the same local phase publication.
    assert json.loads(result)["status"] == "ok"
    decision = json.loads(state)["phases"]["select"]
    assert (decision["status"], decision["phase_status"]) == (status, expected)
    assert [e["status"] for e in json.loads(history)["entries"]] == [expected]
    if client is not None:
        client.report_progress.assert_awaited_once()
        message = client.report_progress.await_args.kwargs["message"]
        assert "private-value" not in message
        assert PipelineProgress.model_validate_json(message).outcome == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["absent", "ok", "slow", "failed", "disconnected"])
@pytest.mark.parametrize("passed", [True, False])
async def test_public_gate_delivery_preserves_result(mode: str, passed: bool) -> None:
    client = _notification_client(mode)
    result = {
        "preflight_passed": passed,
        "checks_performed": ["lint", "tests"],
        "total_errors": int(not passed),
        "checks": [{"name": "lint", "status": "error", "message": "private-value"}],
    }
    with (
        patch.object(gate, "run_quality_gate_with_env", return_value=result) as work,
        patch.object(instrumentation, "emit", side_effect=OSError("private-value")),
    ):
        reply = await gate.run_quality_gate(ctx=client)

    _ = work.assert_awaited_once()
    assert reply["preflight_passed"] is passed
    assert "private-value" not in str(reply.get("agent_log"))
    if client is not None:
        client.report_progress.assert_awaited_once()
        # BELIEF: The MCP notification carries a typed event in its message field.
        message = client.report_progress.await_args.kwargs["message"]
        event = QualityGateProgress.model_validate_json(message)
        assert event.outcome == (
            PhaseStatus.COMPLETED if passed else PhaseStatus.FAILED
        )
        assert (event.checks_completed, event.checks_total) == (2, 2)
        assert event.errors_found == int(not passed)
        assert "private-value" not in message


@pytest.mark.asyncio
async def test_cancel_during_delivery_does_not_repeat_publication() -> None:
    entered = asyncio.Event()
    client = AsyncMock()

    async def block(*args: object, **kwargs: object) -> None:
        entered.set()
        await _stalled_client()

    client.log.side_effect = RuntimeError("private-value")
    client.report_progress.side_effect = block
    task = asyncio.ensure_future(
        pipeline_handoff(
            operation="write",
            pipeline="implement",
            phase="select",
            data={"status": "failed"},
            ctx=client,
        )
    )
    _ = await asyncio.wait_for(entered.wait(), timeout=2)
    _ = task.cancel()

    # BELIEF: The stability wrapper exposes cancellation as an MCP error response.
    reply = json.loads(await task)
    assert (reply["status"], reply["error"]) == ("error", "CancelledError")
    history = await pipeline_handoff(operation="read_log", pipeline="implement")
    # BELIEF: Cancellation after publication leaves exactly one persisted failure.
    assert [e["status"] for e in json.loads(history)["entries"]] == ["failed"]


def test_phase_callback_failure_preserves_checks() -> None:
    callback = MagicMock(side_effect=RuntimeError("private-value"))
    baseline = execute_all_checks(MagicMock(), "python", [], False, None, 0.9)

    result = execute_all_checks(
        MagicMock(), "python", [], False, None, 0.9, phase_callback=callback
    )

    callback.assert_called_once()
    assert result == baseline


def test_closed_loop_drops_unscheduled_notification() -> None:
    loop = asyncio.new_event_loop()
    client = AsyncMock()
    callback = make_phase_progress_callback(client, loop)
    loop.close()

    assert callback is not None
    callback(1, 2)

    client.report_progress.assert_not_called()


@pytest.mark.parametrize("result", ["invalid", "null", '{"status":"error"}'])
def test_invalid_handoff_cannot_report_success(result: str) -> None:
    with patch.object(instrumentation, "get_agent_log_context", side_effect=OSError):
        event = instrumentation.emit_pipeline_handoff_log(
            "read", "commit", None, result
        )

    assert event is not None
    assert event.outcome == PhaseStatus.FAILED


@pytest.mark.asyncio
async def test_task_failure_survives_failed_reporter() -> None:
    client = _notification_client("failed")
    assert client is not None
    error = ValueError("original task failure")

    with (
        patch(
            "cortex.tools.session.pipeline_handoff._dispatch_sync", side_effect=error
        ) as work,
        pytest.raises(ValueError) as raised,
    ):
        _ = await pipeline_handoff(operation="read", pipeline="implement", ctx=client)

    assert raised.value is error
    _ = work.assert_called_once()
    client.log.assert_awaited_once()
