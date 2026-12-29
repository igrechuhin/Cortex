"""The same scoped request survives independent stdio clients and one import."""

import json
from pathlib import Path
from typing import cast

import pytest
from mcp import ClientSession

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from tests.helpers.runtime_protocol import call_runtime, connect_runtime
from tests.tools.test_queue_selection import (
    seed_queue_plans,
    selection_payload,
    wait_payload,
)


def _server(root: Path, item: dict[str, str] | None = None) -> list[str]:
    # AI: These isolated processes supply synthetic policy bytes, never a host grant.
    grant = {
        "server_root": str(root),
        "project_root": str(root),
        "reader": None,
        "can_import": True,
    }
    rows = json.dumps([grant]).encode()
    held = get_cortex_path(root, CortexResourceType.PLANS) / "held.md"
    holds = json.dumps({str(held): "host-only sentinel"}).encode()
    answers = _answers(root, item)
    return [
        "-c",
        (
            "import runpy\n"
            "from cortex.core import operator_plan_holds\n"
            "from cortex.experience import decision_authority\n"
            "from cortex.tools.session import decision_queue\n"
            f"operator_plan_holds.read_administrator_policy = lambda path: {holds!r}\n"
            f"decision_queue.read_administrator_policy = lambda path: {rows!r}\n"
            f"decision_authority.read_administrator_policy = lambda path: {answers!r}\n"
            "runpy.run_module('cortex.main', run_name='__main__')\n"
        ),
    ]


def _answers(root: Path, item: dict[str, str] | None) -> bytes:
    if not item:
        return b"[]"
    record = {
        "project_root": str(root),
        "request_id": item["request_id"],
        "request_digest": item["evidence"],
        "responder": "fixture",
        "kind": "system",
        "verdict": "approve",
        "expires_at": "2099-01-01T00:00:00Z",
    }
    return json.dumps([record]).encode()


async def _call(
    session: ClientSession, operation: str, **kwargs: object
) -> dict[str, object]:
    return await call_runtime(
        session, "pipeline_handoff", operation=operation, pipeline="implement", **kwargs
    )


async def _selection(session: ClientSession, expected: str) -> None:
    graph = await call_runtime(session, "plan", operation="graph")
    brief = await call_runtime(session, "session", operation="start")
    preview = await _call(session, "preview")

    candidate = cast(list[str], graph["do_candidates"])[0]
    assert "brief" in brief, brief
    summary = cast(dict[str, object], brief["brief"])
    assert candidate == preview["selected_plan"] == expected
    assert Path(str(summary["next_work_plan_path"])).stem == expected, summary


async def _open(root: Path) -> dict[str, str]:
    async with connect_runtime(
        root, "queue-first", server_args=_server(root)
    ) as session:
        run = await _call(session, "init")
        selected = await _call(
            session, "write", phase="select", data=selection_payload(root)
        )
        assert selected["status"] == "ok", selected
        waiting = await _call(
            session, "decision", data=wait_payload(str(run["run_id"]))
        )
        assert waiting["status"] == "ok", waiting
        first = await _call(session, "queue", data={"limit": 1})
        assert first["status"] == "ok" and first["count"] == 2, first
        assert "host-only sentinel" not in str(first)

        second = await _call(
            session, "queue", data={"limit": 1, "cursor": first["cursor"]}
        )
        assert second["cursor"] is None
        item = cast(list[dict[str, str]], second["items"])[0]
        assert item["request_id"] == waiting["request_id"]
        await _selection(session, "free")
        return item


@pytest.mark.integration
@pytest.mark.timeout(150)
async def test_queue_restart(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path.resolve() / "project"
    roadmap = seed_queue_plans(root)
    _ = (roadmap.parent / "activeContext.md").write_text("# Active Context\n")
    _ = (root / "pyproject.toml").write_text("# Inert selection project")
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    item = await _open(root)
    fields = {k: item[k] for k in ("project", "item_id", "revision")}
    send = {**fields, "command": "respond", "request_id": item["request_id"]}

    async with connect_runtime(
        root, "queue-second", server_args=_server(root, item)
    ) as session:
        detail = await _call(session, "queue", data=fields)
        assert detail["item"] == item
        answer = await _call(session, "decision", data=send)
        assert answer["state"] == "answered", answer
        await _selection(session, "free")

    async with connect_runtime(
        root, "queue-third", server_args=_server(root, item)
    ) as session:
        assert (await _call(session, "decision", data=send))["status"] == "stale"
        assert (await _call(session, "queue", data=fields))["status"] == "stale"
        command = {
            "command": "continue",
            "request_id": item["request_id"],
            "run_id": item["run_id"],
        }
        result = await _call(session, "decision", data=command)
        assert result["dispatched"], result
        await _selection(session, "review")
