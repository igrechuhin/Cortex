"""Protect MCP stdout and keep terminal renderer dependencies in adapters."""

# cspell:words writev

import ast
from pathlib import Path

import pytest

# AI: Match functions, not whole modules. Import-time output is unsafe even here.
_STDOUT_OWNERS = {
    ("cli/preflight.py", "main"),
    ("health_check/__main__.py", "main"),
    ("setup/plugin_start.py", "main"),
    ("setup/plugin_verification.py", "main"),
    ("setup/updates/__main__.py", "update_cli"),
    ("tools/files/markdown_lint_core.py", "run_markdown_lint_cli"),
    ("benchmarks/framework.py", "BenchmarkRunner.run_all"),
    ("benchmarks/framework.py", "BenchmarkRunner.save_results"),
    ("benchmarks/framework.py", "BenchmarkRunner.generate_markdown_report"),
}
_RENDERERS = ("rich", "typer", "click", "tqdm", "textual", "colorama", "cortex.cli")
_STDOUT = ("sys.stdout", "sys.__stdout__")


class _OutputGuard(ast.NodeVisitor):
    def __init__(self, path: str) -> None:
        self.path = path
        self.scope: list[str] = []
        self.names: dict[str, str] = {}
        self.errors: list[str] = []

    def _qualified_target(self, node: ast.expr) -> str:
        if isinstance(node, ast.Name):
            return self.names.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return f"{self._qualified_target(node.value)}.{node.attr}"
        return ""

    def _check_renderer(self, name: str, line: int) -> None:
        if not self.path.startswith(("core/", "services/", "experience/", "tools/")):
            return
        banned: tuple[str, ...] = _RENDERERS
        if not self.path.startswith("tools/"):
            banned += ("cortex.tools.logging",)
        if any(name == mod or name.startswith(f"{mod}.") for mod in banned):
            self.errors.append(f"{self.path}:{line}: renderer {name}")

    def visit_Import(self, node: ast.Import) -> None:
        for item in node.names:
            self._check_renderer(item.name, node.lineno)
            if item.asname:
                self.names[item.asname] = item.name

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        module = node.module or ""
        if node.level:
            parts = ["cortex", *self.path.split("/")[:-1]]
            prefix = len(parts) + 1 - node.level
            module = ".".join([*parts[:prefix], module]).rstrip(".")
        for item in node.names:
            name = f"{module}.{item.name}"
            self._check_renderer(name, node.lineno)
            self.names[item.asname or item.name] = name

    def visit_Assign(self, node: ast.Assign) -> None:
        for target in node.targets:
            if isinstance(target, ast.Name):
                self.names[target.id] = self._qualified_target(node.value)
        self.generic_visit(node)

    def _output_scope(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
    ) -> None:
        previous = self.names
        self.names = previous.copy()
        self.scope.append(node.name)
        self.generic_visit(node)
        _ = self.scope.pop()
        self.names = previous

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._output_scope(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._output_scope(node)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._output_scope(node)

    def _is_stdout_call(self, node: ast.Call) -> bool:
        target = self._qualified_target(node.func)
        if target in ("print", "builtins.print"):
            stream = next((kw.value for kw in node.keywords if kw.arg == "file"), None)
            return (
                stream is None
                or (isinstance(stream, ast.Constant) and stream.value is None)
                or self._qualified_target(stream) in _STDOUT
            )
        if target in ("os.write", "os.writev") and node.args:
            fd = node.args[0]
            if isinstance(fd, ast.Constant):
                return fd.value == 1
            return isinstance(fd, ast.Call) and self._qualified_target(fd.func) in (
                "sys.stdout.fileno",
                "sys.__stdout__.fileno",
            )
        direct = target.startswith(("sys.stdout.", "sys.__stdout__."))
        return direct and target.endswith((".write", ".writelines"))

    def visit_Call(self, node: ast.Call) -> None:
        if self._is_stdout_call(node):
            if (self.path, ".".join(self.scope)) not in _STDOUT_OWNERS:
                self.errors.append(f"{self.path}:{node.lineno}: direct stdout")
        self.generic_visit(node)


def _output_violations(path: str, source: str) -> list[str]:
    guard = _OutputGuard(path)
    guard.visit(ast.parse(source, filename=path))
    return guard.errors


def test_output_ownership() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "cortex"

    errors = [
        error
        for path in sorted(root.rglob("*.py"))
        for error in _output_violations(
            path.relative_to(root).as_posix(), path.read_text(encoding="utf-8")
        )
    ]

    assert not errors, "\n".join(errors)


@pytest.mark.parametrize(
    "source",
    [
        "print('debug')",
        "import sys as s\ns.stdout.buffer.write(b'data')",
        "from sys import stdout as out\nprint('oops', file=out)",
        "import os as process\nprocess.write(1, b'data')",
        "from os import write as send\nsend(sys.stdout.fileno(), data)",
        "from builtins import print as show\nshow('debug')",
        "target = sys.stdout\ntarget.writelines(lines)",
        "from rich.console import Console",
        "import click as terminal",
        "from cortex import cli",
        "from ..tools.logging import logger",
    ],
)
def test_output_guard_rejects_bypasses(source: str) -> None:
    path = "core/work.py"
    errors = _output_violations(path, f"# print('comment')\n{source}")
    assert len(errors) == 1
    assert errors[0].startswith(f"{path}:{2 + source.count(chr(10))}:")


@pytest.mark.parametrize("path", ["cli/preflight.py", "setup/plugin_start.py"])
def test_output_guard_limits_exceptions_to_adapter_entrypoints(path: str) -> None:
    source = """import sys
def main():
    print("allowed")
def helper():
    print("bad")
print("warning", file=sys.stderr)
value = "sys.stdout.write('example')"
"""

    errors = _output_violations(path, source)

    assert errors == [f"{path}:5: direct stdout"]
