"""Passive transport health and running Cortex workflow evidence."""

import asyncio

from cortex.core.constants import MCP_TOOL_TIMEOUT_FAST
from cortex.core.mcp_stability import check_connection_health
from cortex.core.models import OperationStatus
from cortex.discovery.published_inventory import published_tool_names
from cortex.server import mcp

from .connection_models import MCPHealthCheckResponse
from .readiness_capabilities import Capabilities
from .runtime_capabilities import RuntimeEvidence, runtime_evidence


async def _evidence() -> RuntimeEvidence | None:
    try:
        async with asyncio.timeout(MCP_TOOL_TIMEOUT_FAST):
            return runtime_evidence(await Capabilities.inspect())
    except Exception:
        # AI: missing optional evidence must not mask transport health.
        return None


# AI: the client must inspect old servers before the first write. Regular tool
# telemetry and manager initialization can themselves mutate a project.
@mcp.resource(uri="cortex://health/connection")
async def health_check() -> str:
    """Report transport metrics and workflow compatibility without starting a run."""
    try:
        health = await check_connection_health()
    except Exception as error:
        return MCPHealthCheckResponse(
            status=OperationStatus.ERROR,
            error="Connection failed",
            error_type=type(error).__name__,
        ).model_dump_json(exclude_none=True)
    if health.long_running_holder not in published_tool_names():
        health = health.model_copy(update={"long_running_holder": None})
    result = MCPHealthCheckResponse(
        status=OperationStatus.SUCCESS, health=health, runtime=await _evidence()
    )
    return result.model_dump_json(exclude={"error", "error_type"})


async def check_mcp_connection_health_resource() -> str:
    """Resource: MCP connection health. Read via cortex://health/connection."""
    return await health_check()
