"""Describe Commit preparation without capturing or authorizing a Git tree."""

from pathlib import Path

from cortex.tools.execution.pre_commit_descriptive_names import DESCRIPTIVE_NAMES_CHECK
from cortex.tools.execution.pre_commit_documentation import (
    documentation_paths_from_diff,
    staged_changes,
)
from cortex.tools.execution.pre_commit_helpers_language import detect_or_use_language
from cortex.tools.execution.pre_commit_ordered import OrderedCheck
from cortex.tools.execution.swift_test_impact import (
    swift_change_paths,
    swift_test_fallback,
)

from .workflow_preview import Finding, Preparation, PreviewRequest, WorkflowPreview


def _checks(documentation: bool) -> list[str]:
    checks = [DESCRIPTIVE_NAMES_CHECK]
    if not documentation:
        checks.extend(
            [
                OrderedCheck.FORMAT,
                OrderedCheck.SYNAPSE_FORMAT,
                OrderedCheck.SYNAPSE_LINT,
            ]
        )
    checks.extend([OrderedCheck.MARKDOWN, OrderedCheck.SPELLING])
    if not documentation:
        checks.append(OrderedCheck.QUALITY)
    checks.extend([OrderedCheck.STATIC_PARITY, OrderedCheck.DOCS])
    if not documentation:
        checks.extend(
            [
                OrderedCheck.FIX_ERRORS,
                OrderedCheck.TYPE_CHECK,
                OrderedCheck.BUILD_PARITY,
            ]
        )
    checks.append(OrderedCheck.CANDIDATE)
    if not documentation:
        checks.append(OrderedCheck.TESTS)
    return checks


def _swift_fallback(root: Path, raw: bytes) -> str | None:
    package = root / "Package.swift"
    if package.is_symlink() or not package.is_file():
        return "unsupported-project-layout"
    try:
        fallback = swift_test_fallback(swift_change_paths(raw))
        return fallback.reason if fallback else None
    except ValueError:
        return "input-or-dependency-discovery-failed"


def _tests(root: Path, raw: bytes, result: WorkflowPreview) -> None:
    detected = detect_or_use_language(None, str(root))
    if isinstance(detected, str):
        result.explain(
            "Tests",
            "No language adapter detected",
            "project markers",
            Finding.UNAVAILABLE,
        )
        return
    language = detected[0].language
    if language != "swift":
        result.explain(
            "Full suite",
            f"Ordered {language} checks use the full suite",
            "language adapter",
            Finding.CONDITIONAL,
        )
        return
    fallback = _swift_fallback(root, raw)
    if fallback:
        result.explain("Full suite", fallback, "Swift test impact", Finding.CONDITIONAL)
    else:
        # AI: dumping the manifest executes package code and creates scratch files.
        result.explain(
            "Selected targets unknown",
            "Manifest evaluation, inventory and coverage are required. Missing evidence falls back to the full suite",
            "Swift test impact",
            Finding.UNAVAILABLE,
        )


def _routing(root: Path, raw: bytes, result: WorkflowPreview) -> None:
    documentation = bool(documentation_paths_from_diff(root, raw))
    result.checks = _checks(documentation)
    if documentation:
        result.explain(
            "Documentation only",
            "All staged blobs match trusted Markdown. Tests and coverage do not apply",
            "staged paths, modes and content",
            Finding.CONDITIONAL,
        )
    else:
        result.explain(
            "Full checks",
            "The staged diff is mixed or lacks verified documentation evidence",
            "staged paths, modes and content",
            Finding.CONDITIONAL,
        )
        _tests(root, raw, result)
    result.explain(
        "Reuse unverified",
        "Only a matching authorized run, fresh receipt and unchanged inputs can skip checks. Otherwise start at the first check",
        "ordered Commit receipt",
        Finding.UNAVAILABLE,
    )


def _preparation(request: PreviewRequest, result: WorkflowPreview) -> None:
    result.preparation_paths = request.paths
    reason = (
        "All eligible changes excluding local runtime files"
        if request.scope == Preparation.ALL
        else "Only requested paths"
    )
    result.explain(
        "Preparation required",
        reason + ". Final checks depend on the new index",
        "request scope",
        Finding.UNAVAILABLE,
    )


def explain_commit(
    root: Path, result: WorkflowPreview, request: PreviewRequest
) -> None:
    """Separate requested scope from the index that is observable now."""
    if result.candidate is None:
        result.explain(
            "No candidate",
            "Git metadata is unavailable",
            "project root",
            Finding.UNAVAILABLE,
        )
        return
    raw = staged_changes(root)
    result.staged_paths = [p.decode() for p in raw.split(b"\0")[1::2]]
    if request.scope != Preparation.STAGED:
        _preparation(request, result)
    elif not result.staged_paths:
        result.explain("No candidate", "The index has no staged changes", "Git index")
        return
    else:
        _routing(root, raw, result)
    _effects(result, request)


def _effects(result: WorkflowPreview, request: PreviewRequest) -> None:
    result.explain(
        "Execution prerequisites",
        "Checkpoint before preparation. Verify ownership, clean inputs and the exact staged tree again before commit",
        "Commit preflight",
        Finding.CONDITIONAL,
    )
    result.side_effects_if_executed = ["create a checkpoint"]
    if request.scope != Preparation.STAGED:
        result.side_effects_if_executed.append("stage eligible changes in scope")
    result.side_effects_if_executed.extend(
        ["run checks until blocked", "create an authorized local commit if verified"]
    )
