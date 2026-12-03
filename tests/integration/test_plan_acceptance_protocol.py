"""Exercise acceptance transitions through a fresh Cortex MCP process."""

import json
import os
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import cast

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.types import ListRootsResult, Root, TextContent
from pydantic import FileUrl

pytestmark = [pytest.mark.integration, pytest.mark.timeout(120)]

_REQUIRED = "- [required] coverage | Meet coverage | Review measured coverage | >= 95%"
_RECOMMENDED = "- [recommended] aspirational | Improve tests | Review coverage | >= 99%"
_EVIDENCE = "[coverage report](../../report.md)"


def _prepare_root(root: Path) -> None:
    memory = root / ".cortex/memory-bank"
    memory.mkdir(parents=True)
    _ = (memory / "roadmap.md").write_text(
        "# Roadmap\n\n## Future Enhancements\n\n## Pending plans (from .cortex/plans)\n"
    )
    _ = (memory / "activeContext.md").write_text("# Active Context\n")
    _ = (memory / "progress.md").write_text("# Progress\n")


def _server_parameters(root: Path) -> StdioServerParameters:
    checkout = Path(__file__).resolve().parents[2]
    environment = {
        key: value
        for key, value in os.environ.items()
        if key not in {"CORTEX_SESSION_ID", "CORTEX_PIPELINE_SESSION_ID"}
    }
    environment.update(
        CORTEX_USE_FALLBACK_ROOT="0",
        CORTEX_AUTO_RESTART="0",
        CORTEX_SKIP_SYNAPSE_UPDATE="1",
        PYTHONPATH=str(checkout / "src"),
    )
    return StdioServerParameters(
        command=sys.executable, args=["-m", "cortex.main"], cwd=root, env=environment
    )


@asynccontextmanager
async def _acceptance_session(tmp_path: Path) -> AsyncIterator[ClientSession]:
    """Open and close the MCP task groups in the test task."""
    root = tmp_path.resolve()
    _prepare_root(root)

    async def roots(context: object) -> ListRootsResult:
        return ListRootsResult(roots=[Root(uri=FileUrl(root.as_uri()), name="fixture")])

    async with stdio_client(_server_parameters(root)) as (reader, writer):
        async with ClientSession(reader, writer, list_roots_callback=roots) as session:
            _ = await session.initialize()
            yield session


async def _call(
    session: ClientSession, operation: str, **args: object
) -> dict[str, object]:
    result = await session.call_tool("plan", {"operation": operation, **args})
    assert not result.is_error, result.content
    response = next(
        item.text for item in result.content if isinstance(item, TextContent)
    )
    return cast(dict[str, object], json.loads(response))


def _document(slug: str, criteria: str, depends_on: str = "") -> str:
    return (
        f"---\ntitle: {slug}\nstatus: PENDING\nexecution: agent\n"
        f"depends_on: [{depends_on}]\n---\n\n## Goal\n\nVerify plan behavior.\n\n"
        f"## Success Criteria\n\n{criteria}\n"
    )


async def _create(session: ClientSession, slug: str, criteria: str) -> None:
    result = await _call(
        session, "create", plan_title=slug, slug=slug, content=_document(slug, criteria)
    )
    assert result["status"] == "success", result


async def _register(
    session: ClientSession, slug: str, status: str = "PENDING"
) -> dict[str, object]:
    return await _call(
        session,
        "register",
        plan_title=slug,
        description="Lifecycle fixture.",
        status=status,
        plan_file_name=f"{slug}.md",
    )


async def _enrich(
    session: ClientSession, slug: str, **updates: object
) -> dict[str, object]:
    current = await _call(session, "get", slug=slug)
    return await _call(
        session,
        "enrich",
        slug=slug,
        content=json.dumps({"expected_sha256": current["content_sha256"], **updates}),
    )


async def _record_coverage(
    session: ClientSession, slug: str, percent: str
) -> dict[str, object]:
    return await _enrich(
        session,
        slug,
        results=[
            {
                "criterion_id": "coverage",
                "outcome": "pass",
                "actual": percent,
                "evidence": _EVIDENCE,
            }
        ],
    )


async def _complete(
    session: ClientSession, slug: str, *, include_filename: bool = True
) -> dict[str, object]:
    return await _call(
        session,
        "complete",
        plan_title=slug,
        summary="Verified acceptance.",
        completion_date="2026-12-01",
        progress_entry=f"**{slug}** - COMPLETE. Verified acceptance.",
        plan_file_name=f"{slug}.md" if include_filename else None,
    )


def _read_file(root: Path, slug: str) -> Path:
    return root / f".cortex/plans/{slug}.md"


async def test_plan_acceptance_controls_explicit_and_graph_readiness(
    tmp_path: Path,
) -> None:
    async with _acceptance_session(tmp_path) as session:
        slug = "coverage-check"
        await _create(session, slug, "- [required] coverage | unfinished definition")
        assert (await _register(session, slug))["status"] == "success"
        explicit = await _register(session, slug, "READY")
        fallback = await _call(
            session,
            "register",
            plan_title=slug,
            status="READY",
            description=f"Lifecycle fixture. Plan: .cortex/plans/{slug}.md",
        )
        graph = await _call(session, "graph")
        assert explicit["status"] == "error" and fallback["status"] == "error"
        assert slug not in cast(list[str], graph["ready"])
        assert slug not in cast(list[str], graph["do_candidates"])
        change = await _enrich(
            session,
            slug,
            criteria=[_REQUIRED],
            reason="Define coverage",
            replace_draft=True,
        )
        assert change["status"] == "success", change
        assert (await _register(session, slug, "READY"))["status"] == "success"
        graph = await _call(session, "graph")
        assert slug in cast(list[str], graph["do_candidates"])


async def _create_staged_plan(session: ClientSession, slug: str) -> None:
    created = await _call(
        session,
        "create",
        slug=slug,
        plan_title=slug,
        planning_mode="step",
        content=_document(slug, ""),
    )
    assert created["status"] == "success", created
    approved = await _call(session, "approve_step", slug=slug, step_section="goal")
    assert approved["status"] == "success", approved
    bodies = {
        "context": "A minimal staged plan.",
        "implementation_steps": "### Step 1\n\nImplement the change.",
        "verification": _REQUIRED,
        "testing": "Run tests.",
    }
    for key, body in bodies.items():
        staged = await _call(session, "continue_step", slug=slug, content=body)
        assert staged["status"] == "success", staged
        approved = await _call(session, "approve_step", slug=slug, step_section=key)
        assert approved["status"] == "success", approved


async def test_plan_acceptance_seals_staged_plan_on_publication(tmp_path: Path) -> None:
    async with _acceptance_session(tmp_path) as session:
        slug = "staged-acceptance"
        await _create_staged_plan(session, slug)
        result = await _call(
            session,
            "finalize_step",
            slug=slug,
            plan_title=slug,
            status="READY",
            description="Publish the staged fixture.",
        )
        assert result["status"] == "success", result
        plan = await _call(session, "get", slug=slug)
        assert "acceptance: 1" in str(plan["content"])
        graph = await _call(session, "graph")
        assert slug in cast(list[str], graph["do_candidates"])


async def _assert_threshold_refusal(
    session: ClientSession, root: Path, slug: str
) -> None:
    path = _read_file(root, slug)
    roadmap = root / ".cortex/memory-bank/roadmap.md"
    original = roadmap.read_bytes()
    _ = (root / "report.md").write_text('{"preflight_passed": true, "coverage": 94.4}')
    missing = await _complete(session, slug)
    updated = await _record_coverage(session, slug, "94.4%")
    rejected = await _complete(session, slug)
    without_path = await _complete(session, slug, include_filename=False)
    register_done = await _register(session, slug, "DONE")
    assert "requires a passing outcome" in str(missing["error"])
    assert updated["status"] == "success", updated
    assert "94.4% does not meet >= 95%" in str(rejected["error"])
    assert "requires plan_file_name" in str(without_path["error"])
    assert register_done["status"] == "error", register_done
    assert "execution: agent" in path.read_text()
    assert roadmap.read_bytes() == original


async def test_plan_acceptance_threshold_refuses_then_agent_retries_and_archives(
    tmp_path: Path,
) -> None:
    async with _acceptance_session(tmp_path) as session:
        slug = "coverage-regression"
        await _create(session, slug, f"{_REQUIRED}\n{_RECOMMENDED}")
        assert (await _register(session, slug))["status"] == "success"
        await _assert_threshold_refusal(session, tmp_path, slug)
        weaker = _REQUIRED.replace("95%", "94%")
        refused = await _enrich(
            session, slug, criteria=[weaker], reason="Lower the bar"
        )
        assert "Duplicate acceptance criterion" in str(refused["error"])
        _ = (tmp_path / "report.md").write_text(
            '{"preflight_passed": true, "coverage": 95}'
        )
        ready = await _record_coverage(session, slug, "95%")
        assert ready["status"] == "success", ready
        completed = await _complete(session, slug)
        assert completed["status"] == "success", completed
        assert (await _complete(session, slug))["idempotent_replay"] is True
        archive = Path(str(completed["archive_path"]))
        actual = archive.read_text().replace(" | pass | 95%", " | pass | 94.4%")
        _ = archive.write_text(actual)
        conflict = await _complete(session, slug)
        assert conflict["status"] == "error", conflict
        assert slug not in cast(list[str], (await _call(session, "graph"))["done"])


def _set_fixture_status(path: Path, status: str) -> None:
    updated = path.read_text().replace("status: PENDING", f"status: {status}")
    _ = path.write_text(updated)


async def test_plan_completion_replay_preserves_unrelated_state(tmp_path: Path) -> None:
    async with _acceptance_session(tmp_path) as session:
        memory = tmp_path / ".cortex/memory-bank"
        historical_log = memory / "log.md"
        historical_content = b"# Operations Log\n\nExisting history.\n"
        _ = historical_log.write_bytes(historical_content)
        slug = "completed-coverage"
        await _create(session, slug, _REQUIRED)
        assert (await _register(session, slug))["status"] == "success"
        assert (await _record_coverage(session, slug, "95%"))["status"] == "success"
        first = await _complete(session, slug)
        assert first["status"] == "success", first
        unrelated_slug = "unrelated-plan"
        unrelated = _read_file(tmp_path, unrelated_slug)
        _ = unrelated.write_text(_document(unrelated_slug, ""))
        assert (await _register(session, unrelated_slug))["status"] == "success"
        _set_fixture_status(unrelated, "BLOCKED")
        tracked = (unrelated, memory / "roadmap.md", historical_log)
        before = [target.read_bytes() for target in tracked]
        assert before[-1] == historical_content

        replay = await _complete(session, slug)

        assert replay["status"] == "success", replay
        assert replay["idempotent_replay"] is True
        assert [target.read_bytes() for target in tracked] == before


async def test_plan_acceptance_gates_bulk_archive_and_preserves_legacy_contract(
    tmp_path: Path,
) -> None:
    async with _acceptance_session(tmp_path) as session:
        new = "bulk-versioned"
        legacy = "bulk-legacy"
        await _create(session, new, _REQUIRED)
        assert (await _register(session, new))["status"] == "success"
        old = _read_file(tmp_path, legacy)
        _ = old.write_text(_document(legacy, ""))
        assert (await _register(session, legacy))["status"] == "success"
        graph = await _call(session, "graph")
        assert legacy in cast(list[str], graph["do_candidates"])
        new_path = _read_file(tmp_path, new)
        pending = new_path.read_text()
        _set_fixture_status(new_path, "COMPLETE")
        _set_fixture_status(old, "COMPLETE")
        refused = await _call(session, "archive_completed")
        assert f"{legacy}.md" in cast(list[str], refused["archived"])
        assert f"{new}.md" not in cast(list[str], refused["archived"])
        assert "requires a passing outcome" in str(refused["errors"])
        assert new_path.is_file()
        _ = new_path.write_text(pending)
        assert (await _record_coverage(session, new, "95%"))["status"] == "success"
        _set_fixture_status(new_path, "COMPLETE")
        passed = await _call(session, "archive_completed")
        assert f"{new}.md" in cast(list[str], passed["archived"])
        assert new not in (tmp_path / ".cortex/memory-bank/roadmap.md").read_text()


async def test_plan_acceptance_guards_archived_status_repair(tmp_path: Path) -> None:
    async with _acceptance_session(tmp_path) as session:
        slug = "archived-repair"
        await _create(session, slug, _REQUIRED)
        active = _read_file(tmp_path, slug)
        archive = active.parent / "archive/Other" / active.name
        archive.parent.mkdir(parents=True)
        _ = active.rename(archive)
        request = {"slug": slug, "status": "DONE", "include_archive": True}
        rejected = await _call(session, "repair_status", **request)
        assert "requires a passing outcome" in str(rejected["error"])
        assert "status: PENDING" in archive.read_text()
        _ = archive.rename(active)
        result = await _record_coverage(session, slug, "95%")
        assert result["status"] == "success", result
        _ = active.rename(archive)
        passed = await _call(session, "repair_status", **request)
        assert passed["status"] == "success", passed
        assert "status: DONE" in archive.read_text()
