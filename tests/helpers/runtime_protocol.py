"""Launch a fresh local Cortex process bound to one temporary workspace."""

import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import ListRootsResult, Root, TextContent
from pydantic import FileUrl


@asynccontextmanager
async def connect_runtime(root: Path, session_id: str) -> AsyncIterator[ClientSession]:
    source = Path(__file__).resolve().parents[2] / "src"
    parameters = StdioServerParameters(
        command=sys.executable,
        args=["-m", "cortex.main"],
        cwd=root,
        env={
            **os.environ,
            "PYTHONPATH": str(source),
            "CORTEX_PIPELINE_SESSION_ID": session_id,
            "CORTEX_SKIP_SYNAPSE_UPDATE": "1",
            "CORTEX_USE_FALLBACK_ROOT": "0",
            "CORTEX_EXPERIENCE_RECORDING": "1",
        },
    )

    async def roots(context: object) -> ListRootsResult:
        return ListRootsResult(
            roots=[Root(uri=FileUrl(root.as_uri()), name="runtime-fixture")]
        )

    async with stdio_client(parameters) as (reader, writer):
        async with ClientSession(reader, writer, list_roots_callback=roots) as session:
            _ = await session.initialize()
            yield session


async def call_runtime(
    session: ClientSession, tool: str, **arguments: object
) -> dict[str, object]:
    result = await session.call_tool(tool, arguments)
    raw = "\n".join(
        item.text for item in result.content if isinstance(item, TextContent)
    )
    assert not result.is_error, raw
    data = cast(dict[str, object], json.loads(raw))
    inner = data.get("result", data)
    return cast(
        dict[str, object], json.loads(inner) if isinstance(inner, str) else inner
    )
