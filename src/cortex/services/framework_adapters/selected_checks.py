"""Non-mutating source checks for explicit selected-test quality gates."""

import subprocess
from pathlib import Path

from cortex.core.path_resolver import get_venv_bin_path

from .base import CheckResult, FrameworkAdapter
from .python_adapter import PythonAdapter
from .swift_adapter import SwiftAdapter
from .swift_build_timeout import swift_build_timeout
from .swift_formatting import run_swift_format


def _check_command(
    root: Path, command: list[str], check_type: str, timeout: int = 300
) -> CheckResult:
    """Capture command failures without applying source changes or skipping checks."""
    try:
        completed = subprocess.run(
            command,
            cwd=root,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        output = completed.stdout + completed.stderr
        errors = [] if completed.returncode == 0 else [output or f"{check_type} failed"]
    except (OSError, subprocess.SubprocessError) as exc:
        output = str(exc)
        errors = [output]
    return CheckResult(
        check_type=check_type,
        success=not errors,
        output=output,
        errors=errors,
        files_modified=[],
    )


def check_python_lint(root: Path) -> CheckResult:
    """Validate the lint rules without rewriting the candidate."""
    ruff = get_venv_bin_path(root) / "ruff"
    return _check_command(
        root,
        [str(ruff), "check", "--no-fix", "--no-fix-only", "src/", "tests/"],
        "lint",
    )


def check_python_format(root: Path, *, stop_on_error: bool = False) -> CheckResult:
    """Validate Black and import ordering without rewriting the candidate."""
    bin_path = get_venv_bin_path(root)
    formatting = _check_command(
        root, [str(bin_path / "black"), "--check", "src/", "tests/"], "format"
    )
    if not formatting.success and stop_on_error:
        return formatting
    ruff = [str(bin_path / "ruff"), "check", "--no-fix", "--no-fix-only"]
    imports = _check_command(root, [*ruff, "--select", "I", "src/", "tests/"], "format")
    formatting.success = formatting.success and imports.success
    formatting.output += "\n" + imports.output
    formatting.errors.extend(imports.errors)
    return formatting


def selected_source_checks(
    adapter: FrameworkAdapter,
    timeout: int | None = None,
) -> tuple[CheckResult, CheckResult]:
    """Return read-only lint and format checks; never call mutating adapter methods."""
    root = adapter.project_root
    if isinstance(adapter, PythonAdapter):
        return check_python_lint(root), check_python_format(root)
    if isinstance(adapter, SwiftAdapter):
        if not adapter.has_package_swift():
            raise ValueError("Selected source checks require Swift Package Manager")
        lint = _check_command(
            root, ["swift", "build"], "lint", swift_build_timeout(timeout)
        )
        formatting = run_swift_format(root, check=True)
        return lint, formatting
    raise ValueError("Selected source checks support only Python and SwiftPM adapters")
