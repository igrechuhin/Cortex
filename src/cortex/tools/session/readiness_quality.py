"""Resolve effective quality prerequisites without invoking an adapter or command."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from cortex.core.quality_gate_config import (
    DEFAULT_TEST_TIMEOUT,
    load_quality_gate_config,
    quality_gate_config_path,
)
from cortex.services.framework_adapters.base import FrameworkAdapter
from cortex.services.framework_adapters.java_adapter import JavaAdapter
from cortex.services.framework_adapters.kotlin_adapter import KotlinAdapter
from cortex.services.framework_adapters.php_adapter import PhpAdapter
from cortex.services.framework_adapters.python_adapter import PythonAdapter
from cortex.services.framework_adapters.python_adapter_checks import (
    get_type_check_script_path,
)
from cortex.services.framework_adapters.swift_adapter import SwiftAdapter
from cortex.services.language_quality_router import LanguageQualityRouter
from cortex.tools.execution.pre_commit_helpers_language import detect_or_use_language
from cortex.tools.execution.pre_commit_markdown_tool import resolve_approved_rumdl

from .pipeline_handoff_session import passive_session_id
from .readiness import Finding, Severity, compare

_COMMANDS = {
    "typescript": ("npm", "npx"),
    "javascript": ("npm", "npx"),
    "go": ("go",),
    "rust": ("cargo",),
    "csharp": ("dotnet",),
}


def _effective_timeout(root: Path) -> tuple[int, str]:
    from cortex.tools.execution.pre_commit_zero_arg_tools import quality_gate_inputs

    project = quality_gate_config_path(root)
    if project.exists() and (not project.is_file() or project.stat().st_size > 262144):
        raise ValueError
    config = load_quality_gate_config(root)
    session = passive_session_id(root)
    if session and not re.fullmatch("[a-zA-Z0-9_-]+", session):
        raise ValueError
    # AI: a marker distinguishes an explicit override equal to the default from
    # an absent key. Use the gate's Commit vs Fix ordering, never adopt a run.
    missing = object()
    task = quality_gate_inputs(
        root, {"test_timeout": missing, "gate_intent": None}, session
    )
    value = task["test_timeout"]
    if value is missing or value is None:
        if config.test_timeout is not None:
            return config.test_timeout, "project quality policy"
        return DEFAULT_TEST_TIMEOUT, "global default"
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError
    return value, "session checks"


def timeout_finding(root: Path) -> Finding:
    try:
        seconds, source = _effective_timeout(root)
        if seconds.bit_length() > 256:
            raise ValueError
    except (ValueError, OSError, RecursionError):
        return compare(
            "test timeout",
            "invalid configuration",
            "positive seconds",
            "project or session settings",
            "Check the quality policy and active checks task for a positive integer timeout.",
        )
    return Finding(
        component="test timeout",
        observed=f"{seconds}s",
        expected="positive seconds",
        evidence=source,
        severity=Severity.CONFIRMED,
    )


def _executable(name: str, path: str | None, source: str) -> Finding:
    if not path or not Path(path).is_file():
        status = "missing"
    else:
        status = "executable" if os.access(path, os.X_OK) else "permission denied"
    return compare(
        name,
        status,
        "executable",
        source,
        f"Restore {name} in the selected tool environment and check execute permission.",
    )


def _markdown(root: Path) -> Finding:
    try:
        path = str(resolve_approved_rumdl(root))
    except (ValueError, OSError):
        path = None
    return _executable("rumdl", path, "approved Markdown installation")


def _python(adapter: PythonAdapter) -> list[Finding]:
    names = ["python", "ruff", "black"]
    if not get_type_check_script_path(adapter.project_root).exists():
        names.append("pyright")
    findings: list[Finding] = []
    for name in names:
        try:
            path = adapter.get_command(name)
        except FileNotFoundError:
            path = None
        findings.append(
            _executable(name, path, "project or working directory virtualenv")
        )
    return findings


def _commands(adapter: FrameworkAdapter, language: str) -> list[Finding]:
    if isinstance(adapter, PythonAdapter):
        return _python(adapter)
    if isinstance(adapter, PhpAdapter):
        runner = adapter.test_runner_path()
        return [_executable("PHP test runner", runner, "vendor bin or PATH")]
    names: tuple[str, ...]
    if isinstance(adapter, SwiftAdapter):
        names = ("swift",) if adapter.has_package_swift() else ("xcodebuild",)
    elif isinstance(adapter, (JavaAdapter, KotlinAdapter)):
        if adapter.build_tool() == "gradle":
            command = adapter.gradle_wrapper_cmd()[0]
            return [
                _executable("gradle", shutil.which(command), "project wrapper or PATH")
            ]
        names = ("mvn",)
    else:
        names = _COMMANDS.get(language, ())
    return [_executable(name, shutil.which(name), "PATH") for name in names]


def _adapter(root: Path) -> list[Finding]:
    findings: list[Finding] = []
    detection = detect_or_use_language(None, str(root))
    if isinstance(detection, str):
        findings.append(
            compare(
                "quality adapter",
                None,
                "supported language",
                "language detection",
                "Check project markers for a supported language.",
            )
        )
        return findings
    language, location = detection
    name = language.language
    adapter = LanguageQualityRouter.get_adapter(name, location)
    findings.append(
        compare(
            "quality adapter",
            name if adapter else "unavailable",
            name,
            "worker language detection and adapter registry",
            "Enable the adapter for the detected project language.",
        )
    )
    if adapter is not None:
        findings.extend(_commands(adapter, name))
    return findings


def quality(root: Path) -> list[Finding]:
    findings = [timeout_finding(root), _markdown(root)]
    try:
        findings.extend(_adapter(root))
    except (OSError, ValueError, RecursionError, re.error):
        findings.append(
            compare(
                "quality adapter",
                None,
                "supported language",
                "configuration",
                "Check language markers and adapter configuration.",
            )
        )
    return findings
