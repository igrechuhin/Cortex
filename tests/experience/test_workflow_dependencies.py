"""Adversarial host reports and persistence boundaries."""

import json
import sqlite3
from pathlib import Path

import pytest

from cortex.experience import workflow_history
from cortex.experience.workflow_dependencies import (
    DependencyOrigin,
    WorkflowDependency,
    check_dependencies,
    collect_dependencies,
)
from cortex.experience.workflow_history import read_run
from cortex.tools.session.pipeline_handoff_io import op_init, op_mark_running
from cortex.tools.session.workflow_load import op_load_dependencies
from tests.helpers.plugin_sources import generated_workflow


def test_scoped_workflow_loads(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    package = generated_workflow(tmp_path, monkeypatch, "codex")
    root = tmp_path / "workspace"
    directory = root / "run"
    artifacts = directory / "artifacts"
    artifacts.mkdir(parents=True)
    for folder in (package, root, artifacts):
        _ = (folder / "same").write_text("private content")
    inputs = [
        WorkflowDependency(origin=origin, path="same") for origin in DependencyOrigin
    ]

    observed = collect_dependencies(root, inputs * 2, directory)

    assert len(observed) == 3
    assert {item.origin for item in observed} == set(DependencyOrigin)
    assert len({item.target for item in observed}) == 3
    assert len({item.digest for item in observed}) == 1
    check_dependencies(root, directory, observed)
    with pytest.raises(ValueError, match="current workflow"):
        _ = collect_dependencies(root, inputs)
    _ = artifacts.rename(directory / "old")
    artifacts.symlink_to(root)
    with pytest.raises(ValueError, match="Linked workflow"):
        _ = collect_dependencies(root, inputs, directory)


@pytest.mark.parametrize("path", ["../escape", "/etc/passwd", "./file", "a//file"])
def test_noncanonical_workflow_dependency(tmp_path: Path, path: str) -> None:
    dependency = WorkflowDependency(origin=DependencyOrigin.PROJECT, path=path)
    with pytest.raises(ValueError, match="canonical relative"):
        _ = collect_dependencies(tmp_path, [dependency])


def test_bounded_dependency_tree(tmp_path: Path) -> None:
    node = WorkflowDependency(origin=DependencyOrigin.PROJECT, path="0")
    _ = (tmp_path / "0").write_text("data")
    cycle = node.model_copy(update={"children": [node]})

    with pytest.raises(ValueError, match="Cyclic"):
        _ = collect_dependencies(tmp_path, [cycle])
    with pytest.raises(ValueError, match="too large"):
        _ = collect_dependencies(tmp_path, [node] * 129)
    for index in range(1, 9):
        _ = (tmp_path / str(index)).write_text("data")
        node = node.model_copy(update={"path": str(index), "children": [node]})
    with pytest.raises(ValueError, match="too large"):
        _ = collect_dependencies(tmp_path, [node])


def test_changed_link_target(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    link = root / "selected"
    for path in (root / "a", root / "b", tmp_path / "c"):
        _ = path.write_text("same")
    link.symlink_to("a")
    item = WorkflowDependency(origin=DependencyOrigin.PROJECT, path=link.name)
    observed = collect_dependencies(root, [item])

    link.unlink()
    link.symlink_to("b")
    with pytest.raises(ValueError, match="target changed"):
        check_dependencies(root, None, observed)
    with pytest.raises(ValueError, match="Conflicting"):
        _ = collect_dependencies(root, [item], previous=observed)
    link.unlink()
    link.symlink_to("../c")
    with pytest.raises(ValueError, match="outside"):
        _ = collect_dependencies(root, [item])


@pytest.mark.parametrize("dropped", [False, True])
def test_interrupted_dependency_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dropped: bool
) -> None:
    # BELIEF: Successful initialization returns the durable execution ID.
    started = json.loads(op_init(tmp_path, "implement", None))
    run_id = started["run_id"]
    source = tmp_path / "template"
    _ = source.write_text("confidential")
    data = json.dumps(
        {"run_id": run_id, "dependencies": [{"origin": "project", "path": source.name}]}
    )

    def interrupted(root: Path, run: workflow_history.WorkflowRun) -> None:
        if not dropped:
            raise sqlite3.OperationalError("interrupted update")

    monkeypatch.setattr(workflow_history, "_update_run", interrupted)
    result = op_load_dependencies(tmp_path, "implement", data)
    marker = op_mark_running(tmp_path, "implement", "code")

    assert (
        "Incomplete workflow dependency" if dropped else "interrupted update"
    ) in result
    assert "Incomplete workflow dependency" in marker
    assert "confidential" not in read_run(tmp_path, run_id).model_dump_json()
    assert not read_run(tmp_path, run_id).events


def test_loaded_dependency_failures(tmp_path: Path) -> None:
    from cortex.experience.workflow_identity import WorkflowIdentity, WorkflowOptions

    _ = (tmp_path / "file").write_text("version")
    node = WorkflowDependency(origin=DependencyOrigin.PROJECT, path="file")
    options = WorkflowOptions(dependencies=[node])
    identity = WorkflowIdentity.capture(tmp_path, "implement", options)
    assert identity.loaded is not None
    identity.loaded[0].origin = None
    with pytest.raises(ValueError, match="Unknown workflow dependency"):
        identity.check(tmp_path, "implement")
    identity.loaded.clear()
    with pytest.raises(ValueError, match="Incomplete workflow dependency"):
        identity.check(tmp_path, "implement")
    node.digest = "a" * 64
    with pytest.raises(ValueError, match="digest changed"):
        _ = collect_dependencies(tmp_path, [node])
    node.origin = DependencyOrigin.PACKAGE
    with pytest.raises(ValueError, match="package unavailable"):
        _ = collect_dependencies(tmp_path, [node])
    assert "No current workflow" in op_load_dependencies(tmp_path, "implement", None)


def test_declared_prompt_escape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cortex.experience.workflow_identity import WorkflowIdentity, WorkflowOptions

    package = generated_workflow(tmp_path, monkeypatch, "codex")
    prompts = package / "synapse/prompts"
    moved = prompts.rename(tmp_path / "elsewhere")
    prompts.symlink_to(moved)
    options = WorkflowOptions(prompt_sources=["extra.md"])

    with pytest.raises(ValueError, match="outside"):
        _ = WorkflowIdentity.capture(tmp_path, "implement", options)


def test_loaded_dependency_limits(tmp_path: Path) -> None:
    first = WorkflowDependency(origin=DependencyOrigin.PROJECT, path="a")
    _ = (tmp_path / "a").write_text("input")
    saved = collect_dependencies(tmp_path, [first])
    aliases = [saved[0].model_copy(update={"location": str(i)}) for i in range(128)]
    with pytest.raises(ValueError, match="Too many"):
        _ = collect_dependencies(tmp_path, [first], previous=aliases)
