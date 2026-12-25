"""Run isolation, exact source dependencies and versioned metadata."""

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from cortex.core.runtime_state import experience_db_path
from cortex.experience.workflow_history import read_run
from cortex.experience.workflow_identity import WorkflowIdentity, WorkflowOptions
from cortex.tools.session.pipeline_handoff_io import op_clear, op_init


def test_idempotent_initialization_pins_sources(tmp_path: Path) -> None:
    prompt = tmp_path / "entry.md"
    _ = prompt.write_text("private prompt text")
    data = json.dumps({"workflow": {"sources": ["entry.md"], "retry_limit": 2}})
    first = json.loads(op_init(tmp_path, "implement", data))
    again = json.loads(op_init(tmp_path, "implement", None))

    assert first["run_id"] == again["run_id"]
    run = read_run(tmp_path, first["run_id"])
    assert run.identity.options.retry_limit == 2
    assert "private prompt text" not in run.model_dump_json()
    assert json.loads(op_init(tmp_path, "implement", data))["status"] == "ok"
    changed = data.replace("2", "1")
    assert "cannot change" in op_init(tmp_path, "implement", changed)

    _ = op_clear(tmp_path, "implement")
    _ = prompt.write_text("new private prompt")
    second = json.loads(op_init(tmp_path, "implement", data))
    other = read_run(tmp_path, second["run_id"])
    assert other.run_id != run.run_id and other.identity != run.identity
    assert read_run(tmp_path, first["run_id"]) == run


def test_source_checks_detect_target_changes(tmp_path: Path) -> None:
    for name in ("first", "second"):
        _ = (tmp_path / name).write_text("same")
    link = tmp_path / "prompt"
    link.symlink_to("first")
    options = WorkflowOptions(sources=["prompt"])
    identity = WorkflowIdentity.capture(tmp_path, "implement", options)
    _ = (tmp_path / "unrelated").write_text("irrelevant")
    identity.check(tmp_path, "implement")

    link.unlink()
    link.symlink_to("second")
    with pytest.raises(ValueError, match="target changed"):
        identity.check(tmp_path, "implement")
    link.unlink()
    link.symlink_to("first")
    _ = (tmp_path / "first").write_text("changed")
    with pytest.raises(ValueError, match="digest changed"):
        identity.check(tmp_path, "implement")
    link.unlink()
    with pytest.raises(ValueError, match="missing"):
        identity.check(tmp_path, "implement")


def test_identity_bounds_and_missing_metadata(tmp_path: Path) -> None:
    data = json.dumps({"workflow": {"sources": ["../outside"]}})
    assert "project-relative" in op_init(tmp_path, "implement", data)
    outside = tmp_path / "link"
    outside.symlink_to(tmp_path.parent)
    assert "outside" in op_init(
        tmp_path, "implement", data.replace("../outside", "link")
    )
    assert "Cannot persist" in op_init(
        tmp_path, "implement", data.replace("../outside", "absent")
    )
    assert "Reserved" in op_init(tmp_path, "implement", '{"workflow_run_id":"forged"}')
    started = json.loads(op_init(tmp_path, "implement", None))
    with pytest.raises(ValueError, match="Missing"):
        _ = read_run(tmp_path, "missing")
    with closing(sqlite3.connect(experience_db_path(tmp_path))) as connection:
        _ = connection.execute("UPDATE workflow_runs SET body='{}'")
        connection.commit()
    with pytest.raises(ValueError, match="Corrupt"):
        _ = read_run(tmp_path, started["run_id"])


def test_real_staged_fingerprint_tracks_git_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    # AI: use a marker and stub Git output to avoid creating another checkout.
    _ = (tmp_path / ".git").write_text("inert fixture")
    calls: list[str] = []

    def git(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        assert args[:4] == ["git", "--no-optional-locks", "-c", "core.fsmonitor=false"]
        calls.append(args[4])
        return subprocess.CompletedProcess(args, 0, stdout=b"content")

    monkeypatch.setattr(subprocess, "run", git)
    identity = WorkflowIdentity.capture(tmp_path, "commit", WorkflowOptions())
    assert calls == ["rev-parse", "ls-files"] and identity.candidate
    identity.check(tmp_path, "commit")

    def broken(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(args, 128, stdout=b"")

    monkeypatch.setattr(subprocess, "run", broken)
    with pytest.raises(ValueError, match="candidate"):
        identity.check(tmp_path, "commit")


def test_execution_settings_and_source_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "prompt"
    _ = source.write_bytes(b"x" * (4 * 1024 * 1024 + 1))
    with pytest.raises(ValueError, match="too large"):
        _ = WorkflowIdentity.capture(
            tmp_path, "implement", WorkflowOptions(sources=["prompt"])
        )
    identity = WorkflowIdentity.capture(tmp_path, "implement", WorkflowOptions())
    monkeypatch.setenv("CORTEX_STAGED_FINAL_SWIFTPM_PROJECT", str(tmp_path.resolve()))
    with pytest.raises(ValueError, match="settings changed"):
        identity.check(tmp_path, "implement")


def test_inherited_id_requires_durable_claim(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from cortex.tools.session.pipeline_handoff_session import bind_session_id

    monkeypatch.setenv("CORTEX_PIPELINE_SESSION_ID", "unregistered")

    assert bind_session_id(tmp_path, "unregistered") == ""


def test_loaded_schema_dependencies_and_prompt_sources(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prompts = tmp_path / "packaged"
    prompts.mkdir()
    monkeypatch.setenv("CORTEX_WORKFLOW_ROOT", str(prompts))
    _ = (prompts / "do.md").write_text("entry")
    dependency = prompts / "shared.md"
    _ = dependency.write_text("original")
    schemas = tmp_path / ".cortex" / "schemas"
    schemas.mkdir(parents=True)
    _ = (schemas / "default.yaml").write_text(
        "name: default\ndescription: Active\ninherits: parent\nphases: []\n"
    )
    parent = schemas / "parent.yaml"
    _ = parent.write_text("name: parent\ndescription: Original\nphases: []\n")
    options = WorkflowOptions(prompt_sources=["shared.md"])
    identity = WorkflowIdentity.capture(tmp_path, "implement", options)

    _ = (schemas / "unrelated.yaml").write_text("unrelated")
    identity.check(tmp_path, "implement")
    _ = dependency.write_text("changed")
    with pytest.raises(ValueError, match="digest changed"):
        identity.check(tmp_path, "implement")
    _ = dependency.write_text("original")
    _ = parent.write_text("name: parent\ndescription: Changed\nphases: []\n")
    with pytest.raises(ValueError, match="digest changed"):
        identity.check(tmp_path, "implement")
    parent.unlink()
    with pytest.raises(ValueError, match="schema unavailable"):
        identity.check(tmp_path, "implement")
