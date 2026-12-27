"""Exercise the public diagnostic through its passive and normal server boundaries."""

import json
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.usage_context import get_current_project_root, set_current_project_root
from cortex.discovery.published_inventory import published_tool_names
from cortex.server import mcp
from cortex.tools.session.connection_health import health_check
from cortex.tools.session.connection_models import MCPHealthCheckResponse
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from cortex.tools.session.readiness import Readiness, Severity
from cortex.tools.session.readiness_capabilities import Capabilities

_PRIVATE = "private-sentinel"
_BLOCKED = (
    "subprocess.Popen",
    "os.system",
    "socket.create_connection",
    "socket.socket.connect",
    "pathlib.Path.mkdir",
    "pathlib.Path.write_text",
    "pathlib.Path.write_bytes",
    "cortex.core.project_root_resolver._root_from_request",
    "cortex.tools.session.pipeline_handoff._dispatch",
    "cortex.tools.session.pipeline_handoff_session.get_session_id",
    "cortex.tools.execution.pre_commit_worker.resolve_adapter_worker",
)


async def _inspect(root: Path) -> str:
    previous = get_current_project_root()
    set_current_project_root(root)
    try:
        return await pipeline_handoff(operation="diagnose")
    finally:
        set_current_project_root(previous)


async def test_readiness_does_not_execute_or_disclose(tmp_path: Path) -> None:
    config = get_cortex_path(tmp_path, CortexResourceType.CONFIG)
    config.mkdir(parents=True)
    _ = (config / "quality-gate.json").write_text(json.dumps({"secret": _PRIVATE}))
    _ = (tmp_path / "pyproject.toml").write_text(f'[project]\nname="{_PRIVATE}"')
    before = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    with ExitStack() as stack:
        calls = [
            stack.enter_context(patch(target, side_effect=AssertionError(target)))
            for target in _BLOCKED
        ]
        raw = await _inspect(tmp_path)
        for call in calls:
            call.assert_not_called()
    assert before == {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    assert len(raw.encode()) <= 16384
    assert _PRIVATE not in raw and str(tmp_path) not in raw
    report = Readiness.model_validate_json(raw)
    assert report.status is Severity.BLOCKED
    assert "invalid configuration" in report.text


async def test_diagnostic_preserves_health_and_inventory(tmp_path: Path) -> None:
    original = {tool.name for tool in await mcp.list_tools()}
    with patch("cortex.core.mcp_stability_usage.get_current_managers", return_value={}):
        before = MCPHealthCheckResponse.model_validate_json(await health_check())
        raw = await _inspect(tmp_path)
        after = MCPHealthCheckResponse.model_validate_json(await health_check())
    assert original == {tool.name for tool in await mcp.list_tools()}
    assert original <= set(published_tool_names())
    assert "diagnose" not in published_tool_names()
    assert before.status == after.status and before.health and after.health
    assert before.health.model_fields_set == after.health.model_fields_set
    assert Readiness.model_validate_json(raw).findings
    assert before.runtime and before.runtime == after.runtime
    # BELIEF: the public diagnostic and resource describe the same process.
    assert json.loads(raw)["runtime"] == before.runtime.model_dump(mode="json")


async def test_non_object_package_keeps_the_runtime_fallback(tmp_path: Path) -> None:
    _ = (tmp_path / "package.json").write_text(json.dumps([_PRIVATE]))

    raw = await _inspect(tmp_path)

    findings = Readiness.model_validate_json(raw).findings
    adapter = next(item for item in findings if item.component == "quality adapter")
    assert adapter.observed == "javascript"
    assert _PRIVATE not in raw


@pytest.mark.parametrize("alternative", ["phase", "data", "pipeline"])
async def test_diagnostic_rejects_routing_fields(alternative: str) -> None:
    with patch(
        "cortex.tools.session.pipeline_handoff._dispatch", new_callable=AsyncMock
    ) as invoke:
        raw = await pipeline_handoff(
            "diagnose",
            pipeline=_PRIVATE if alternative == "pipeline" else "default",
            phase=_PRIVATE if alternative == "phase" else None,
            data=(
                {"operation": "init", "value": _PRIVATE}
                if alternative == "data"
                else None
            ),
        )
        invoke.assert_not_awaited()
    assert _PRIVATE not in raw and json.loads(raw)["status"] == "error"


async def test_readiness_bounds_errors_and_size(tmp_path: Path) -> None:
    with patch.object(Capabilities, "inspect", side_effect=OSError(_PRIVATE)):
        raw = await _inspect(tmp_path)
    assert _PRIVATE not in raw and json.loads(raw)["status"] == "unknown"
    with patch(
        "cortex.tools.session.readiness_quality.resolve_approved_rumdl",
        side_effect=ValueError(_PRIVATE),
    ):
        result = await _inspect(tmp_path)
        assert _PRIVATE not in result and "Restore rumdl" in result
    with patch("cortex.tools.session.environment_readiness._MAX_RESPONSE_BYTES", 1):
        assert json.loads(await _inspect(tmp_path))["status"] == "unknown"


async def test_uncached_diagnostics_use_the_launch_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cortex.core import project_root_resolver

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(project_root_resolver, "cached_root", None)
    project = '[project]\nname="cortex"\nversion="98.76.54"'
    _ = (tmp_path / "pyproject.toml").write_text(project)
    with patch(
        "cortex.tools.session.environment_readiness.get_current_project_root",
        return_value=None,
    ):
        report = Readiness.model_validate_json(await pipeline_handoff("diagnose"))
    assert report.findings[0].expected == "98.76.54"
    assert report.findings[0].severity is Severity.WARNING
    assert report.findings[1].observed is None
