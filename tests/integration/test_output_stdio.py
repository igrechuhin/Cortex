"""Exercise raw protocol frames and typed event parity over an SDK stdio session."""

from pathlib import Path

import pytest
from mcp import ClientSession
from mcp.types import JSONRPCNotification, JSONRPCResponse, jsonrpc_message_adapter
from pydantic import RootModel, TypeAdapter

from cortex.core.phase_outcomes import PhaseStatus
from cortex.core.progress_types import PipelineProgress, QualityGateProgress
from cortex.tools.logging.models import LogEvent
from cortex.tools.session.pipeline_handoff_io import EventLogEntry
from tests.helpers.runtime_protocol import call_runtime, connect_runtime

pytestmark = [pytest.mark.integration, pytest.mark.timeout(120)]

type _Progress = PipelineProgress | QualityGateProgress
_EVENTS = RootModel[_Progress]
_SESSION = "output-test"
_SERVER = Path(__file__).resolve().parents[1] / "helpers" / "output_server.py"


async def _exercise_output(
    client: ClientSession, root: Path, events: list[_Progress]
) -> None:
    async def collect(
        progress: float, total: float | None, message: str | None
    ) -> None:
        assert message and progress == total == 1
        events.append(_EVENTS.model_validate_json(message).root)

    async def publish(phase: str, data: dict[str, str]) -> None:
        result = await call_runtime(
            client,
            "pipeline_handoff",
            collect,
            operation="write",
            pipeline="implement",
            phase=phase,
            data=data,
        )
        assert result.get("status") == "ok"

    await publish("select", {"status": "passed", "selected_step": "output"})
    for passed in (True, False):
        if not passed:
            (root / "fail").touch()
        response = await call_runtime(client, "run_quality_gate", collect)
        assert response.get("preflight_passed") is passed
    (root / "disconnected").touch()
    await publish("code", {"status": "failed"})


def _wire_progress(root: Path) -> list[_Progress]:
    wire = (root / "wire").read_bytes()
    assert wire.endswith(b"\n")
    assert b"private-" not in wire and b"child-stderr" not in wire
    assert b"fixture check failed" not in wire
    frames = [jsonrpc_message_adapter.validate_json(line) for line in wire.splitlines()]
    assert sum(isinstance(frame, JSONRPCResponse) for frame in frames) >= 5
    events: list[_Progress] = []
    for frame in frames:
        if isinstance(frame, JSONRPCNotification):
            if frame.method == "notifications/progress":
                # BELIEF: The SDK has validated the envelope and progress token.
                assert frame.params and "progressToken" in frame.params
                events.append(_EVENTS.model_validate_json(frame.params["message"]).root)
    return events


def _compare_channels(root: Path, events: list[_Progress]) -> None:
    diagnostics = (root / "diagnostics").read_text()
    assert "private-" not in diagnostics and "child-stderr" not in diagnostics
    assert "Test progress delivery failed" in diagnostics
    assert "fixture check failed" in diagnostics
    logs = [
        LogEvent.model_validate_json(line)
        for line in diagnostics.splitlines()
        if line.startswith('{"event":')
    ]
    cli = [log.progress for log in logs if log.progress is not None]
    assert cli[:-1] == events == _wire_progress(root)
    assert cli[-1].phase == "code" and cli[-1].outcome == PhaseStatus.FAILED
    assert events[0].phase == "select"
    gates = [event for event in events if isinstance(event, QualityGateProgress)]
    assert [g.outcome for g in gates] == [PhaseStatus.COMPLETED, PhaseStatus.FAILED]
    assert [(g.checks_completed, g.checks_total, g.errors_found) for g in gates] == [
        (1, 1, 0),
        (1, 1, 1),
    ]


@pytest.mark.asyncio
async def test_stdio_output_isolation(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    events: list[_Progress] = []
    args = ["-P", str(_SERVER)]

    with (root / "diagnostics").open("w") as diagnostics:
        async with connect_runtime(
            root, _SESSION, server_args=args, diagnostics=diagnostics
        ) as client:
            await _exercise_output(client, root, events)
    async with connect_runtime(root, _SESSION) as reconnected:
        history = await call_runtime(
            reconnected, "pipeline_handoff", operation="read_log", pipeline="implement"
        )

    assert (root / "calls").read_text().splitlines() == ["0", "1"]
    assert (root / "attempted").exists()
    _compare_channels(root, events)
    # BELIEF: Interleaved gate feedback is separate from these workflow decisions.
    rows = TypeAdapter(list[EventLogEntry]).validate_python(history["entries"])
    assert [(e.phase, e.status) for e in rows if e.phase in ("select", "code")] == [
        ("select", "completed"),
        ("code", "failed"),
    ]
