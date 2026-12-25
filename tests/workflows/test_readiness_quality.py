"""Compare passive observations with the production adapter and gate resolution."""

import json
import os
from pathlib import Path
from unittest.mock import patch

import pytest

from cortex.core.path_resolver import (
    CortexResourceType,
    get_cortex_path,
    get_venv_bin_path,
)
from cortex.core.quality_gate_config import (
    effective_test_timeout,
    quality_gate_config_path,
)
from cortex.services.language_quality_router import LanguageQualityRouter
from cortex.tools.execution.pre_commit_worker import resolve_adapter_worker
from cortex.tools.execution.pre_commit_zero_arg_tools import quality_gate_inputs
from cortex.tools.session.readiness import Readiness, Severity
from cortex.tools.session.readiness_capabilities import Capabilities
from cortex.tools.session.readiness_quality import quality, timeout_finding

_SESSION = "CORTEX_PIPELINE_SESSION_ID"
_PRIVATE = "private-sentinel"


def _project(root: Path, value: int) -> Path:
    path = quality_gate_config_path(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(json.dumps({"test_timeout": value}))
    return path


def _task(root: Path, pipeline: str, value: int) -> Path:
    path = get_cortex_path(root, CortexResourceType.SESSION) / "local" / pipeline
    path.mkdir(parents=True, exist_ok=True)
    task = path / "checks-task.json"
    _ = task.write_text(
        json.dumps({"test_timeout": value, "gate_intent": "ordered-full"})
    )
    return task


def _assert_budget(root: Path, source: str, seconds: int) -> None:
    defaults: dict[str, object] = {
        "gate_intent": None,
        "test_timeout": effective_test_timeout(root),
    }
    runtime = quality_gate_inputs(root, defaults)
    observation = timeout_finding(root)
    assert runtime["test_timeout"] == seconds
    assert observation.observed == f"{seconds}s"
    assert observation.evidence == source


def test_runtime_budget_matches_explicit_and_inherited_scopes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_SESSION, "local")
    _assert_budget(tmp_path, "global default", 900)
    _ = _project(tmp_path, 901)
    _assert_budget(tmp_path, "project quality policy", 901)
    commit = _task(tmp_path, "commit", 901)
    _assert_budget(tmp_path, "session checks", 901)
    fix = _task(tmp_path, "fix", 123)
    os.utime(fix, (300, 300))
    os.utime(commit, (100, 100))
    _assert_budget(tmp_path, "session checks", 123)
    os.utime(commit, (500, 500))
    _assert_budget(tmp_path, "session checks", 901)


@pytest.mark.parametrize(
    "raw",
    ["{}", "[]", "{", '{"test_timeout":0}', '{"test_timeout":"private-sentinel"}'],
)
def test_invalid_project_config_is_actionable(tmp_path: Path, raw: str) -> None:
    path = _project(tmp_path, 500)
    _ = path.write_text(raw)
    item = timeout_finding(tmp_path)
    assert item.severity is Severity.BLOCKED
    assert item.remediation and _PRIVATE not in item.model_dump_json()


@pytest.mark.parametrize(
    "raw",
    ["[]", "{", '{"test_timeout":0}', '{"test_timeout":true}', '{"test_timeout":3.5}'],
)
def test_invalid_session_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, raw: str
) -> None:
    monkeypatch.setenv(_SESSION, "local")
    task = _task(tmp_path, "commit", 500)
    _ = task.write_text(raw)
    assert timeout_finding(tmp_path).severity is Severity.BLOCKED


def test_passive_task_boundaries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(_SESSION, "../invalid")
    assert timeout_finding(tmp_path).severity is Severity.BLOCKED
    monkeypatch.setenv(_SESSION, "local")
    path = _task(tmp_path, "commit", 10**99)
    assert timeout_finding(tmp_path).severity is Severity.BLOCKED
    _ = path.write_bytes(bytes(262145))
    assert timeout_finding(tmp_path).severity is Severity.BLOCKED
    path.unlink()
    path.symlink_to(tmp_path / "missing")
    assert timeout_finding(tmp_path).severity is Severity.BLOCKED
    _ = _project(tmp_path, 50).write_bytes(bytes(262145))
    assert timeout_finding(tmp_path).severity is Severity.BLOCKED


def test_python_executable_precedence_and_permissions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    _ = (tmp_path / "pyproject.toml").write_text("[project]")
    tools = get_venv_bin_path(tmp_path)
    tools.mkdir(parents=True)
    (tools / "ruff").touch(0o600)
    (tools / "python").touch(0o700)
    results = {f.component: f for f in quality(tmp_path)}
    assert results["quality adapter"].observed == "python"
    assert results["python"].observed == "executable"
    assert results["ruff"].observed == "permission denied"
    assert results["black"].severity is Severity.BLOCKED
    assert results["pyright"].observed == "missing"


@pytest.mark.parametrize(
    ("marker", "command"),
    [
        ("Package.swift", "swift"),
        ("Sample.xcodeproj", "xcodebuild"),
        ("pom.xml", "mvn"),
        ("build.gradle", "gradle"),
        ("go.mod", "go"),
        ("composer.json", "PHP test runner"),
        ("Cargo.toml", "cargo"),
        ("tsconfig.json", "npm"),
        ("Example.csproj", "dotnet"),
    ],
)
def test_active_adapter_matches_worker(
    tmp_path: Path, marker: str, command: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    (tmp_path / marker).touch()
    worker = resolve_adapter_worker(str(tmp_path))
    assert not isinstance(worker, dict)
    findings = {f.component: f for f in quality(tmp_path)}
    assert findings["quality adapter"].observed == worker[1].language
    assert findings[command].severity is Severity.BLOCKED
    assert "python" not in findings


def test_unavailable_and_inactive_adapters(tmp_path: Path) -> None:
    with patch(
        "cortex.tools.session.readiness_quality.detect_or_use_language",
        return_value=_PRIVATE,
    ):
        report = Readiness(findings=quality(tmp_path))
    assert report.findings[-1].severity is Severity.UNKNOWN
    assert _PRIVATE not in report.model_dump_json()
    (tmp_path / "go.mod").touch()
    with patch.object(LanguageQualityRouter, "get_adapter", return_value=None):
        assert quality(tmp_path)[-1].severity is Severity.BLOCKED
    with patch.object(
        LanguageQualityRouter, "get_adapter", side_effect=ValueError(_PRIVATE)
    ):
        assert quality(tmp_path)[-1].severity is Severity.UNKNOWN


async def test_registry_and_contract_drift(monkeypatch: pytest.MonkeyPatch) -> None:
    from cortex.discovery.published_inventory import published_tool_names
    from cortex.server import mcp
    from cortex.tools.session.phase_contracts import RESULT_MODELS

    live = await Capabilities.inspect()
    assert live.tools == {tool.name for tool in await mcp.list_tools()}
    # AI: caller visibility can hide protected tools outside an agent session.
    live.tools = set(published_tool_names())
    assert all(f.severity is Severity.CONFIRMED for f in live.findings())
    assert live.tools
    live.tools.discard("run_docs_gate")
    live.tools.add(_PRIVATE)
    live.handoff.discard("resume")
    live.plan.discard("complete")
    monkeypatch.delitem(RESULT_MODELS["commit"], "candidate")
    report = Readiness(findings=live.findings())
    assert report.status is Severity.BLOCKED
    assert _PRIVATE not in report.model_dump_json()
    for missing in ("candidate", "run_docs_gate", "resume", "complete"):
        assert f"missing {missing}" in report.text


async def test_inventory_failure_unknown_and_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from cortex.server import mcp
    from cortex.tools.session import readiness_capabilities

    with patch.object(mcp, "list_tools", side_effect=RuntimeError(_PRIVATE)):
        inventory = await Capabilities.inspect()
    assert inventory.findings()[0].severity is Severity.UNKNOWN
    monkeypatch.setattr(readiness_capabilities, "validate_phase", str)
    empty = Capabilities(tools=set(), plan=set(), handoff=set())
    report = Readiness(findings=empty.findings())
    assert _PRIVATE not in report.model_dump_json()
    assert all(f.severity is Severity.BLOCKED for f in report.findings)


def test_empty_directory_does_not_scan_unrelated_descendants(tmp_path: Path) -> None:
    from cortex.services.framework_adapters.detection import detect_language_at_path

    with patch.object(Path, "rglob", side_effect=AssertionError) as recursive:
        assert detect_language_at_path(tmp_path) is None
        recursive.assert_not_called()
    (tmp_path / "build.gradle").touch()
    (tmp_path / "Main.kt").touch()
    detected = detect_language_at_path(tmp_path)
    assert detected and detected[0].language == "kotlin"
