# cspell:words RDWR
"""Run the documented examples in a disposable, process-isolated fixture."""

import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.usage_context import set_current_managers, set_current_project_root
from cortex.tools.plans.crud_models import CreatePlanResult
from cortex.tools.plans.plan import plan
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from cortex.tools.session.readiness import Readiness
from cortex.tools.session.workflow_preview import WorkflowPreview
from tests.workflows.scenarios import PROMPTS
from tests.workflows.test_commit_preview import PreviewIndex
from tests.workflows.test_commit_wf import successful_commit
from tests.workflows.test_do_scenarios import successful_do
from tests.workflows.walkthrough_decisions import recovery_examples, swift_examples

PLAN_BODY = """---
title: Example
status: PENDING
execution: agent
---

# Example

## Goal

Change example.py to add two numbers.

## Success Criteria

- [required] sum | Add numbers | Add 2 and 3 | Returns 5
"""


async def _create_example(root: Path) -> str:
    raw = await plan(
        operation="create", title="Example", slug="example", content=PLAN_BODY
    )
    result = CreatePlanResult.model_validate_json(raw)
    assert result.file_path, result
    created = Path(result.file_path)
    assert created.is_file() and created.is_relative_to(root)
    # AI: Registration belongs to the simulated planner. Supply the exact
    # roadmap entry to the ordinary selector without bootstrapping a real wiki.
    memory = get_cortex_path(root, CortexResourceType.MEMORY_BANK)
    memory.mkdir(parents=True, exist_ok=True)
    row = f"- **Example** - PENDING - Plan: {created.relative_to(root).as_posix()}"
    _ = (memory / "roadmap.md").write_text(
        f"# Roadmap\n## Active Work (in progress)\n{row}\n"
    )
    return f"status={result.status}"


async def _preview_commit(root: Path) -> str:
    root.mkdir()
    _ = (root / ".git").write_bytes(b"marker")
    _ = (root / "pyproject.toml").write_text("")
    set_current_project_root(root)
    index = PreviewIndex(root)
    index.paths = ("example.py",)
    with patch("subprocess.run", index.git):
        raw = await pipeline_handoff(operation="preview", pipeline="commit")
    preview = WorkflowPreview.model_validate_json(raw)
    assert preview.staged_paths == list(index.paths)
    tests = "yes" if "tests" in preview.checks else "no"
    return f"scope={preview.scope} tests={tests}"


async def _readiness() -> str:
    ready = Readiness.model_validate_json(await pipeline_handoff(operation="diagnose"))
    adapter = next(f for f in ready.findings if f.component == "quality adapter")
    return f"adapter={adapter.observed}"


async def _ordinary(root: Path) -> dict[str, str]:
    project = root / "example"
    project.mkdir()
    _ = (project / "pyproject.toml").write_text("")
    set_current_project_root(project)
    set_current_managers({})
    with patch(
        "cortex.core.project_root_resolver.wiki_bootstrapped_roots", {str(project)}
    ):
        created = await _create_example(project)
    selection = WorkflowPreview.model_validate_json(
        await pipeline_handoff(operation="preview", pipeline="implement")
    )
    assert selection.selected_plan == "example"
    done = successful_do()
    assert done.outcome["review_outcome"] == "no_gaps"
    quality = await _readiness()
    staged = await _preview_commit(root / "index")
    local = successful_commit()
    assert local.outcome["success"]
    assert local.phases == ["Preparation", "Checks", "Cleanup"]
    return {
        "/cortex:plan Example": created,
        "/cortex:do --preview": f"selected_plan={selection.selected_plan}",
        "/cortex:do": f"plan={done.artifacts['plan']} calls={len(done.requests)}",
        "/cortex:commit --preview": staged,
        "/cortex:commit": f"commit={local.artifacts['commit']} calls={len(local.requests)}",
        'pipeline_handoff(operation="diagnose")': quality,
    }


def _writes_elsewhere(root: Path, event: str, args: tuple[object, ...]) -> bool:
    if event == "open":
        flags = args[2]
        if not isinstance(flags, int) or not flags & (
            os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC
        ):
            return False
    elif event not in {
        "os.remove",
        "os.rmdir",
        "os.rename",
        "os.mkdir",
        "os.chmod",
        "sqlite3.connect",
    }:
        return False
    paths = args[:2] if event == "os.rename" else args[:1]
    return any(
        not Path(os.fsdecode(path)).resolve().is_relative_to(root)
        for path in paths
        if isinstance(path, (str, bytes))
    )


def _guard(root: Path) -> dict[str, str]:
    # AI: This interpreter runs only the demo. An audit hook outlives nested
    # mocks and preserves evidence even when an adapter catches a refusal.
    node = shutil.which("node")
    assert node
    runner = str(Path(__file__).with_name("runner.cjs"))
    refused: list[str] = []

    def audit(event: str, args: tuple[object, ...]) -> None:
        if not active:
            return
        process = event == "subprocess.Popen" and (
            args[0] != node or args[1] != [node, runner]
        )
        network = event in {"socket.connect", "socket.getaddrinfo", "socket.sendto"}
        shell = event in {"os.system", "os.exec", "os.posix_spawn"}
        if process or network or shell or _writes_elsewhere(root, event, args):
            refused.append(event)
            raise PermissionError(f"Unexpected demo effect: {event}")

    active = True
    sys.addaudithook(audit)
    try:
        results = asyncio.run(_run(root))
        assert not refused, refused
        return results
    finally:
        active = False


async def _run(root: Path) -> dict[str, str]:
    with pytest.MonkeyPatch.context() as state:
        state.chdir(root)
        state.setenv("HOME", str(root))
        state.setenv("XDG_STATE_HOME", str(root / "state"))
        state.setenv("CORTEX_EXPERIENCE_RECORDING", "1")
        state.setenv("CORTEX_SKIP_SYNAPSE_UPDATE", "1")
        state.delenv("CORTEX_WORKFLOW_ROOT", raising=False)
        state.delenv("NODE_OPTIONS", raising=False)
        state.setenv("CORTEX_PIPELINE_SESSION_ID", "walkthrough")
        state.setenv("CORTEX_SESSION_ID", "walkthrough")
        state.setattr(tempfile, "tempdir", str(root))
        state.setattr(
            "cortex.tools.logging.instrumentation.get_agent_log_context",
            lambda: ("demo", None, None),
        )
        # AI: Keep the presentation output focused on decisions. Exceptions
        # and guard failures still reach the terminal.
        with patch("cortex.tools.logging.instrumentation.emit"):
            ordinary = await _ordinary(root)
            recovery = await recovery_examples(root)
        return {**ordinary, **recovery, **swift_examples(root)}


def main() -> None:
    """Only run as a standalone process so the effect guard cannot leak."""
    if not __debug__:
        raise RuntimeError("Run the demo with assertions enabled")
    assert (PROMPTS / "plan.md").is_file()
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder).resolve()
        results = _guard(root)
        print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
