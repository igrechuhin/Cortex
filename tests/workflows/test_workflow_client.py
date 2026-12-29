"""Check a live server and controlled replies before the first workflow write."""

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from mcp import ClientSession
from mcp.types import ReadResourceResult, TextResourceContents

from cortex.discovery.published_inventory import published_tool_names
from cortex.setup.plugin_inventory import PluginHost
from cortex.setup.plugin_verification import PluginVerdict, verify_server
from cortex.tools.session.connection_health import health_check
from cortex.tools.session.connection_models import MCPHealthCheckResponse
from cortex.tools.session.readiness_capabilities import Capabilities
from cortex.tools.session.runtime_build import LOADED_BUILD
from cortex.tools.session.runtime_capabilities import runtime_evidence
from cortex.workflow_client import (
    HEALTH_URI,
    WorkflowRequirements,
    require_runtime,
    start_workflow,
)
from tests.helpers.runtime_protocol import call_runtime, connect_runtime


@pytest.fixture
async def server_health() -> MCPHealthCheckResponse:
    inventory = await Capabilities.inspect()
    inventory.tools = set(published_tool_names())
    report = MCPHealthCheckResponse.model_validate_json(await health_check())
    report.runtime = runtime_evidence(inventory)
    report.runtime.revision = "a" * 40
    return report


def _respond(raw: str) -> AsyncMock:
    client = AsyncMock(spec=ClientSession)
    item = TextResourceContents.model_validate({"uri": HEALTH_URI, "text": raw})
    client.read_resource.return_value = ReadResourceResult(contents=[item])
    return client


async def test_unrelated_contract_and_build_drift_allow_start(
    server_health: MCPHealthCheckResponse,
) -> None:
    runtime = server_health.runtime
    assert runtime
    runtime.build = "0" * 64
    del runtime.surface.phases["commit/docs"]
    runtime.surface.plan.clear()
    runtime.surface.handoff.remove("timeline")
    runtime.fingerprint = runtime.surface.fingerprint()
    client = _respond(server_health.model_dump_json())

    _ = await start_workflow(client, "implement", revision="a" * 40)

    client.read_resource.assert_awaited_once_with(HEALTH_URI)
    client.call_tool.assert_awaited_once_with(
        "pipeline_handoff", {"operation": "init", "pipeline": "implement"}
    )


@pytest.mark.parametrize(
    ("missing", "message"),
    [
        ("tool", "Missing tool pipeline_handoff"),
        ("inventory", "Unknown tool inventory"),
        ("contract", "Missing handoff operation contract"),
        ("diagnose", "Missing handoff operation diagnose"),
        ("phase", "Unknown phase contract implement/code"),
        ("changed", "Incompatible phase contract implement/code"),
        ("transport", "Unhealthy Cortex transport"),
    ],
)
async def test_client_stops_before_initialization(
    server_health: MCPHealthCheckResponse, missing: str, message: str
) -> None:
    runtime = server_health.runtime
    assert runtime and server_health.health
    surface = runtime.surface
    assert surface.tools
    if missing == "tool":
        surface.tools.remove("pipeline_handoff")
    elif missing == "inventory":
        surface.tools = None
    elif missing == "phase":
        del surface.phases["implement/code"]
    elif missing == "changed":
        surface.phases["implement/code"] = "0" * 64
    elif missing == "transport":
        server_health.health.healthy = False
    else:
        surface.handoff.remove(missing)
    runtime.fingerprint = surface.fingerprint()
    client = _respond(server_health.model_dump_json())

    with pytest.raises(RuntimeError, match=message + ".*reconnect"):
        _ = await start_workflow(
            client, "implement", operations=frozenset({"diagnose"})
        )

    client.call_tool.assert_not_called()


async def test_plan_only_requires_its_own_capabilities(
    server_health: MCPHealthCheckResponse,
) -> None:
    runtime = server_health.runtime
    assert runtime
    required = WorkflowRequirements(plan=frozenset({"set_execution"}))
    runtime.surface.handoff.clear()
    runtime.fingerprint = runtime.surface.fingerprint()
    client = _respond(server_health.model_dump_json())
    assert await require_runtime(client, required) == runtime

    runtime.surface.plan.remove("set_execution")
    runtime.fingerprint = runtime.surface.fingerprint()
    client = _respond(server_health.model_dump_json())
    with pytest.raises(RuntimeError, match="Missing plan operation set_execution"):
        _ = await require_runtime(client, required)
    client.call_tool.assert_not_called()


async def test_requested_pin_must_match(
    server_health: MCPHealthCheckResponse,
) -> None:
    assert server_health.runtime
    server_health.runtime.build = None
    client = _respond(server_health.model_dump_json())

    with pytest.raises(RuntimeError, match="Incompatible revision.*reconnect"):
        _ = await start_workflow(client, "implement", revision="b" * 40)
    with pytest.raises(RuntimeError, match="Unknown build.*reconnect"):
        _ = await start_workflow(client, "implement", build="0" * 64)
    with pytest.raises(ValueError, match="Unknown Cortex pipeline"):
        _ = await start_workflow(client, "missing")
    client.call_tool.assert_not_called()


async def test_legacy_health_is_healthy_but_capabilities_stay_unknown(
    server_health: MCPHealthCheckResponse,
) -> None:
    legacy = server_health.model_dump_json(exclude={"runtime"})
    observed = MCPHealthCheckResponse.model_validate_json(legacy)
    assert observed.health and observed.health.healthy and observed.runtime is None
    client = _respond(legacy)

    with pytest.raises(RuntimeError, match="Unknown runtime capabilities.*reconnect"):
        _ = await start_workflow(client, "implement")
    client.call_tool.assert_not_called()


@pytest.mark.parametrize(
    "raw",
    [
        "private-sentinel",
        "x" * 16385,
        json.dumps(
            {"status": "error", "error": "Unknown operation diagnose private-sentinel"}
        ),
    ],
    ids=["malformed", "oversize", "unknown-operation"],
)
async def test_unknown_reply_is_private_and_never_probes_by_writing(raw: str) -> None:
    client = _respond(raw)
    with pytest.raises(RuntimeError, match="Unknown Cortex health.*reconnect") as exc:
        _ = await start_workflow(client, "implement")
    assert "private-sentinel" not in str(exc.value)
    client.call_tool.assert_not_called()


async def test_missing_resource_never_starts() -> None:
    client = _respond("")
    client.read_resource.return_value = ReadResourceResult(contents=[])
    with pytest.raises(RuntimeError, match="Unknown Cortex health response"):
        _ = await start_workflow(client, "implement")
    client.call_tool.assert_not_called()


async def test_checked_start_over_local_stdio(tmp_path: Path) -> None:
    assert LOADED_BUILD
    async with connect_runtime(tmp_path.resolve(), "identity-smoke") as client:
        response = await start_workflow(
            client, "implement", build=LOADED_BUILD, operations=frozenset({"diagnose"})
        )
        assert not response.is_error
        current = await call_runtime(
            client, "pipeline_handoff", operation="read", pipeline="implement"
        )
        # BELIEF: a successful init creates the session returned by read.
        assert current["session_id"] == "identity-smoke"


@pytest.mark.parametrize(
    ("fault", "expected"),
    [
        ("legacy", "Unknown runtime capabilities"),
        ("build", "Incompatible build"),
        ("unknown", "Unknown build"),
        ("operation", "Missing handoff operation preview"),
        ("contract", "Unknown phase contract commit/candidate"),
        ("plan", "Missing plan operation enrich"),
        ("tool", "Missing tool session"),
        ("transport", "Unhealthy Cortex transport"),
        ("malformed", "Unknown Cortex health"),
        ("ok", ""),
    ],
)
async def test_plugin_verification_is_passive_and_bounded(
    server_health: MCPHealthCheckResponse, fault: str, expected: str
) -> None:
    runtime = server_health.runtime
    assert runtime and runtime.build and runtime.surface.tools and server_health.health
    result = PluginVerdict(
        host=PluginHost.CODEX,
        revision="a" * 40,
        synapse_revision="b" * 40,
        inventory="0" * 64,
        expected_build=runtime.build,
        launch=True,
        package=True,
    )
    _alter_plugin_response(server_health, fault)
    client = _respond(
        "private-token" if fault == "malformed" else server_health.model_dump_json()
    )

    await verify_server(client, result)

    client.read_resource.assert_awaited_once_with(HEALTH_URI)
    client.call_tool.assert_not_called()
    assert result.verified == (fault == "ok")
    assert expected in (result.issue or "")
    assert len(result.issue or "") <= 240
    assert "private-token" not in result.model_dump_json()


def _alter_plugin_response(response: MCPHealthCheckResponse, fault: str) -> None:
    runtime = response.runtime
    assert runtime and runtime.surface.tools and response.health
    if fault == "legacy":
        response.runtime = None
    if fault == "build":
        runtime.build = "a" * 64
    if fault == "unknown":
        runtime.build = None
    if fault == "operation":
        runtime.surface.handoff.remove("preview")
    if fault == "contract":
        del runtime.surface.phases["commit/candidate"]
    if fault == "plan":
        runtime.surface.plan.remove("enrich")
    if fault == "transport":
        response.health.healthy = False
    if fault == "tool":
        runtime.surface.tools.remove("session")
        runtime.surface.tools.append("same-count")
    runtime.fingerprint = runtime.surface.fingerprint()
