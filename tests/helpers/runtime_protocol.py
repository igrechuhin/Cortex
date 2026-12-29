"""Launch a fresh local Cortex process bound to one temporary workspace."""

# cspell:words errlog

import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import TextIO, cast

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.dispatcher import ProgressFnT
from mcp.types import ListRootsResult, Root, TextContent
from pydantic import FileUrl


@asynccontextmanager
async def connect_runtime(
    root: Path,
    session_id: str,
    *,
    server_args: list[str] | None = None,
    diagnostics: TextIO | None = None,
) -> AsyncIterator[ClientSession]:
    source = Path(__file__).resolve().parents[2] / "src"
    parameters = StdioServerParameters(
        command=sys.executable,
        args=server_args or ["-m", "cortex.main"],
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

    transport = stdio_client(parameters, errlog=diagnostics or sys.stderr)
    async with transport as (reader, writer):
        async with ClientSession(reader, writer, list_roots_callback=roots) as session:
            _ = await session.initialize()
            yield session


async def call_runtime(
    session: ClientSession,
    tool: str,
    progress_callback: ProgressFnT | None = None,
    /,
    **arguments: object,
) -> dict[str, object]:
    result = await session.call_tool(
        tool, arguments, progress_callback=progress_callback
    )
    raw = "\n".join(
        item.text for item in result.content if isinstance(item, TextContent)
    )
    assert not result.is_error, raw
    data = cast(dict[str, object], json.loads(raw))
    inner = data.get("result", data)
    return cast(
        dict[str, object], json.loads(inner) if isinstance(inner, str) else inner
    )
