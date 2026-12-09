"""Run the Commit and Fix quality checks in dependency and cost order."""

from __future__ import annotations

import argparse
import asyncio
import json
import subprocess
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import Protocol, cast

from cortex.core.models import JsonDict
from cortex.core.usage_context import set_current_project_root
from cortex.services.framework_adapters.base import (
    CheckResult,
    FrameworkAdapter,
    TestResult,
)
from cortex.services.framework_adapters.selected_checks import (
    check_python_format,
    check_python_lint,
)
from cortex.services.framework_adapters.swift_formatting import run_swift_format
from cortex.tools.execution.pre_commit_docs_memory_helpers import (
    run_ordered_docs_checks,
)
from cortex.tools.execution.pre_commit_documentation import DocumentationCommitVerdict
from cortex.tools.execution.pre_commit_final_parity import (
    run_build_parity,
    run_static_parity,
)
from cortex.tools.execution.pre_commit_final_tree import (
    StagedCandidate,
    capture_staged_candidate,
)
from cortex.tools.execution.pre_commit_fix_inputs import capture_fix_inputs
from cortex.tools.execution.pre_commit_helpers_models import (
    CheckStats,
    PreCommitCheck,
    QualityCheckResult,
)
from cortex.tools.execution.pre_commit_markdown_tree import find_broken_staged_links
from cortex.tools.execution.pre_commit_pipeline_processors import process_tests_check
from cortex.tools.execution.pre_commit_pipeline_quality import (
    execute_structural_quality,
)
from cortex.tools.execution.pre_commit_preflight_helpers import (
    markdown_preflight_passed,
)
from cortex.tools.execution.pre_commit_synapse import run_synapse_script
from cortex.tools.execution.pre_commit_tools_run_helpers import (
    build_pre_commit_response,
)
from cortex.tools.execution.swift_commit_tests import (
    SwiftCommitTests,
    ordered_coverage_supported,
)
from cortex.tools.files.markdown_link_validation import format_broken_links_report


class OrderedGate(StrEnum):
    """Determine which ordered checks are applicable."""

    COMMIT = "commit"
    FULL = "ordered-full"
    ALL = "ordered-all"
    MARKDOWN = "markdown-only"
    DOCS = "ordered-docs"


FIX_INPUTS_INTENT = "fix-inputs"
FIX_IDLE_INTENT = "fix-idle"
FIX_GATE_INTENTS = (
    OrderedGate.FULL,
    OrderedGate.ALL,
    OrderedGate.MARKDOWN,
    OrderedGate.DOCS,
)


ordered_gate: ContextVar[OrderedGate | None] = ContextVar("ordered_gate", default=None)


@contextmanager
def ordered_gate_scope(mode: OrderedGate) -> Iterator[None]:
    """Carry the selected checks into the detached job identity and worker."""
    token = ordered_gate.set(mode)
    try:
        yield
    finally:
        ordered_gate.reset(token)


class OrderedCheck(StrEnum):
    """Stable first-blocker identifiers for selecting the relevant repair."""

    FORMAT = "format"
    SYNAPSE_FORMAT = "synapse_format"
    SYNAPSE_LINT = "synapse_lint"
    MARKDOWN = "markdown"
    SPELLING = "spelling"
    FIX_ERRORS = "fix_errors"
    QUALITY = "quality"
    STATIC_PARITY = "static_parity"
    DOCS = "docs"
    TYPE_CHECK = "type_check"
    BUILD_PARITY = "build_parity"
    TESTS = "tests"
    CANDIDATE = "candidate"


_Check = CheckResult | TestResult | QualityCheckResult
_MarkdownLint = Callable[[str], dict[str, object]]


def _staged_link_lint(candidate: StagedCandidate) -> dict[str, object] | None:
    if candidate.tree is None:
        raise ValueError("The candidate has no Git tree for Markdown link validation")
    broken = find_broken_staged_links(Path(candidate.root), candidate.tree)
    if not broken:
        return None
    return {
        "status": "error",
        "files_with_errors": len({link.source_file for link in broken}),
        "output": "Broken Markdown links in the staged Git tree:\n"
        + format_broken_links_report(broken),
    }


class _RequiredMarkdownLint(Protocol):
    def __call__(
        self, project_root: str, *, required_paths: tuple[str, ...] = ()
    ) -> dict[str, object]: ...


class _InputChanged(ValueError):
    """A checker repaired inputs before the completed pass could certify them."""


class _Pass:
    def __init__(
        self,
        on_check: Callable[[OrderedCheck], None] | None,
        candidate: StagedCandidate | None,
    ) -> None:
        self.results: dict[str, _Check] = {}
        self.stats = CheckStats(total_errors=0, total_warnings=0)
        self.input_changed = False
        self.candidate = candidate
        self.documentation: DocumentationCommitVerdict | None = None
        self.markdown: dict[str, object] | None = None
        self.coverage_supported = True
        self.swift_tests: SwiftCommitTests | None = None
        self.on_check = on_check

    def require_candidate(self, root: Path) -> StagedCandidate:
        observed = capture_staged_candidate(root)
        if self.candidate is not None and observed != self.candidate:
            raise ValueError("The staged candidate changed before ordered verification")
        self.candidate = observed
        return observed

    def run(self, name: OrderedCheck, run: Callable[[], _Check]) -> None:
        """Record the first failure even when a tool cannot parse its own error."""
        if self.on_check is not None:
            self.on_check(name)
        try:
            result = run()
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            self.input_changed = isinstance(exc, _InputChanged)
            result = CheckResult(check_type=name, success=False, output=str(exc))
        self.results[name] = result
        self.stats.checks_performed.append(name)
        self.stats.total_warnings += len(result.warnings)
        if isinstance(result, (CheckResult, QualityCheckResult)):
            self.stats.files_modified.extend(result.files_modified)
        if not result.success or result.errors:
            self.stats.total_errors += max(1, len(result.errors))
            raise _Blocked(name)

    def check_markdown(self, root: str, lint: _MarkdownLint) -> CheckResult:
        staged = (
            _staged_link_lint(self.candidate) if self.candidate is not None else None
        )
        self.markdown = staged or {"status": "success", **lint(root)}
        success = markdown_preflight_passed(cast(JsonDict, self.markdown))
        output = str(self.markdown.get("output") or self.markdown.get("error") or "")
        return CheckResult(
            check_type=OrderedCheck.MARKDOWN, success=success, output=output
        )

    def report(self, language: str, blocker: OrderedCheck | None) -> dict[str, object]:
        result: dict[str, object] = dict(
            build_pre_commit_response(self.results, self.stats, language)
        )
        tests = self.results.get(OrderedCheck.TESTS)
        result["full_suite_validated"] = (
            isinstance(tests, TestResult)
            and tests.success
            and tests.tests_run > 0
            and not tests.execution_uncertain
            and (self.swift_tests is None or not self.swift_tests.selected)
        )
        if self.swift_tests is not None:
            result.update(self.swift_tests.report())
        if blocker is not None:
            result.update(
                first_blocking_check=blocker,
                full_suite_validated=False,
                input_changed=self.input_changed,
            )
        return result


class _Blocked(Exception):
    """Terminate this pass at the failed check."""

    def __init__(self, check: OrderedCheck) -> None:
        self.check = check


def _clean(name: str, output: str = "") -> CheckResult:
    return CheckResult(check_type=name, success=True, output=output)


def _format(adapter: FrameworkAdapter, language: str) -> CheckResult:
    if language == "swift":
        return run_swift_format(adapter.project_root, check=True)
    if language == "python":
        return check_python_format(adapter.project_root, stop_on_error=True)
    return adapter.format_code()


def _lint(adapter: FrameworkAdapter, language: str) -> CheckResult:
    if language == "swift":
        # AI: Swift's adapter lint is the same compiler invocation as type checking.
        return _clean("lint", "Compiler lint is checked in the build stage")
    if language == "python":
        return check_python_lint(adapter.project_root)
    return adapter.lint_code()


def _guard_source(
    root: Path, language: str, mode: OrderedGate, check: Callable[[], _Check]
) -> _Check:
    if language in {"python", "swift"}:
        return check()
    # AI: Legacy adapters can rewrite files while checking. Discard that pass
    # immediately so its reformatted input gets fresh checks from the start.
    snapshot = (
        capture_staged_candidate if mode is OrderedGate.COMMIT else capture_fix_inputs
    )
    candidate = snapshot(root)
    result = check()
    if snapshot(root) != candidate:
        raise _InputChanged("Check changed the verification input; start a fresh pass")
    return result


def _script(
    adapter: FrameworkAdapter, language: str, filename: str, name: OrderedCheck
) -> CheckResult:
    return run_synapse_script(adapter.project_root, language, filename, name)


def _docs(root: Path) -> CheckResult:
    set_current_project_root(root)
    try:
        result = asyncio.run(run_ordered_docs_checks())
    finally:
        set_current_project_root(None)
    output = json.dumps(result, default=str)
    return CheckResult(
        check_type=OrderedCheck.DOCS,
        success=result.get("docs_phase_passed") is True,
        output=output,
    )


def _parity(root: Path, run: Callable[[Path], None], name: OrderedCheck) -> CheckResult:
    run(root)
    return _clean(name)


def _run_static_checks(
    checks: _Pass, adapter: FrameworkAdapter, language: str, mode: OrderedGate
) -> None:
    root = adapter.project_root
    checks.run(
        OrderedCheck.SPELLING,
        lambda: _script(adapter, language, "check_spelling.py", OrderedCheck.SPELLING),
    )
    checks.run(
        OrderedCheck.QUALITY,
        lambda: execute_structural_quality(root, language, _clean("lint")),
    )
    checks.run(
        OrderedCheck.STATIC_PARITY,
        lambda: _parity(root, run_static_parity, OrderedCheck.STATIC_PARITY),
    )
    if mode in (OrderedGate.COMMIT, OrderedGate.ALL):
        checks.run(OrderedCheck.DOCS, lambda: _docs(root))
    checks.run(
        OrderedCheck.FIX_ERRORS,
        lambda: _guard_source(root, language, mode, lambda: _lint(adapter, language)),
    )


def _run_tests(
    adapter: FrameworkAdapter, args: argparse.Namespace, coverage: float
) -> TestResult:
    results: dict[str, _Check] = {}
    process_tests_check(
        adapter,
        [PreCommitCheck.TESTS],
        args.timeout,
        coverage,
        results,
        CheckStats(total_errors=0, total_warnings=0),
        progress_callback=None,
        include_slow_tests=False,
    )
    return cast(TestResult, results[PreCommitCheck.TESTS.value])


def _run_first_checks(
    checks: _Pass, adapter: FrameworkAdapter, language: str, mode: OrderedGate
) -> None:
    root = adapter.project_root
    checks.run(
        OrderedCheck.FORMAT,
        lambda: _guard_source(root, language, mode, lambda: _format(adapter, language)),
    )
    checks.run(
        OrderedCheck.SYNAPSE_FORMAT,
        lambda: _script(
            adapter, language, "check_formatting.py", OrderedCheck.SYNAPSE_FORMAT
        ),
    )
    checks.run(
        OrderedCheck.SYNAPSE_LINT,
        lambda: _script(
            adapter, language, "check_linting.py", OrderedCheck.SYNAPSE_LINT
        ),
    )


def _candidate_unchanged(root: Path, expected: StagedCandidate) -> CheckResult:
    if capture_staged_candidate(root) != expected:
        raise ValueError("The staged candidate changed during ordered verification")
    return _clean(OrderedCheck.CANDIDATE)


def _run_ordered_tests(
    checks: _Pass, adapter: FrameworkAdapter, args: argparse.Namespace
) -> TestResult:
    def full() -> TestResult:
        return _run_tests(adapter, args, args.coverage_threshold)

    return (
        full()
        if checks.swift_tests is None
        or getattr(args, "authorized_commit", None) is None
        else checks.swift_tests.run(adapter, args.timeout, full)
    )


def _run_full_pass(
    checks: _Pass,
    adapter: FrameworkAdapter,
    language: str,
    args: argparse.Namespace,
    mode: OrderedGate,
    markdown: Callable[[], CheckResult],
) -> None:
    root = adapter.project_root
    checks.coverage_supported = ordered_coverage_supported(adapter, language)
    candidate = checks.require_candidate(root) if mode is OrderedGate.COMMIT else None
    _run_first_checks(checks, adapter, language, mode)
    checks.run(OrderedCheck.MARKDOWN, markdown)
    _run_static_checks(checks, adapter, language, mode)
    checks.run(OrderedCheck.TYPE_CHECK, adapter.type_check)
    checks.run(
        OrderedCheck.BUILD_PARITY,
        lambda: _parity(root, run_build_parity, OrderedCheck.BUILD_PARITY),
    )
    if candidate is not None:
        checks.run(
            OrderedCheck.CANDIDATE, lambda: _candidate_unchanged(root, candidate)
        )
        if language == "swift":
            checks.swift_tests = SwiftCommitTests(root, candidate)
    checks.run(OrderedCheck.TESTS, lambda: _run_ordered_tests(checks, adapter, args))


def _run_documentation_commit(
    checks: _Pass,
    adapter: FrameworkAdapter,
    language: str,
    markdown: Callable[[], CheckResult],
) -> None:
    root = adapter.project_root
    candidate = checks.require_candidate(root)
    checks.run(OrderedCheck.MARKDOWN, markdown)
    checks.run(
        OrderedCheck.SPELLING,
        lambda: _script(adapter, language, "check_spelling.py", OrderedCheck.SPELLING),
    )
    checks.run(
        OrderedCheck.STATIC_PARITY,
        lambda: _parity(root, run_static_parity, OrderedCheck.STATIC_PARITY),
    )
    checks.run(OrderedCheck.DOCS, lambda: _docs(root))
    checks.run(OrderedCheck.CANDIDATE, lambda: _candidate_unchanged(root, candidate))


def run_ordered_worker_checks(
    args: argparse.Namespace,
    resolve: Callable[[str], dict[str, object] | tuple[FrameworkAdapter, str]],
    markdown_lint: _RequiredMarkdownLint,
    on_check: Callable[[OrderedCheck], None] | None,
    documentation: DocumentationCommitVerdict | None,
    *,
    candidate: StagedCandidate | None = None,
) -> tuple[dict[str, object], dict[str, object] | None]:
    """Bind the staged documentation paths to the Markdown checker."""
    lint = (
        markdown_lint
        if documentation is None
        else partial(markdown_lint, required_paths=documentation.documentation_paths)
    )
    return run_ordered_worker_pass(
        args,
        OrderedGate(args.ordered_gate),
        resolve,
        lint,
        on_check,
        documentation=documentation,
        candidate=candidate,
    )


def run_ordered_worker_pass(
    args: argparse.Namespace,
    mode: OrderedGate,
    resolve: Callable[[str], dict[str, object] | tuple[FrameworkAdapter, str]],
    markdown_lint: _MarkdownLint,
    on_check: Callable[[OrderedCheck], None] | None = None,
    *,
    documentation: DocumentationCommitVerdict | None = None,
    candidate: StagedCandidate | None = None,
) -> tuple[dict[str, object], dict[str, object] | None]:
    """Run every applicable check once and return the exact first failure."""
    checks = _Pass(on_check, candidate if mode is OrderedGate.COMMIT else None)
    if mode is OrderedGate.COMMIT and getattr(args, "authorized_commit", None):
        checks.documentation = documentation
    check_markdown = partial(checks.check_markdown, args.project_root, markdown_lint)

    language = "markdown"
    try:
        if mode in (OrderedGate.MARKDOWN, OrderedGate.DOCS):
            checks.run(OrderedCheck.MARKDOWN, check_markdown)
            if mode is OrderedGate.DOCS:
                checks.run(OrderedCheck.DOCS, lambda: _docs(Path(args.project_root)))
        else:
            if isinstance(resolved := resolve(args.project_root), dict):
                return resolved, None
            adapter, language = resolved
            if checks.documentation is None:
                _run_full_pass(checks, adapter, language, args, mode, check_markdown)
            else:
                _run_documentation_commit(checks, adapter, language, check_markdown)
    except _Blocked as exc:
        return _ordered_report(checks, language, exc.check, args, mode), checks.markdown
    return _ordered_report(checks, language, None, args, mode), checks.markdown


def _ordered_report(
    checks: _Pass,
    language: str,
    blocker: OrderedCheck | None,
    args: argparse.Namespace,
    mode: OrderedGate,
) -> dict[str, object]:
    result = checks.report(language, blocker)
    if checks.documentation is not None:
        result.update(checks.documentation.report())
    elif mode is OrderedGate.COMMIT:
        result["coverage_supported"] = checks.coverage_supported
    if mode in (OrderedGate.FULL, OrderedGate.ALL):
        result["coverage_threshold"] = args.coverage_threshold
        result["coverage_supported"] = checks.coverage_supported
    return result
