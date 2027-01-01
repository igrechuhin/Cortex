"""Optional static capsule evaluation against exact project revisions.

Run from Cortex with explicit repository paths. The evaluator changes no sources.
"""

from __future__ import annotations

import argparse
import hashlib
import statistics
import subprocess
import time
from pathlib import Path

from pydantic import BaseModel

from cortex.core.token_counter import TokenCounter
from cortex.tools.context.prompt_capsule import (
    CapsuleManifest,
    CapsuleReference,
    CapsuleRequest,
    PromptCapsule,
    extract_markdown_section,
    render_prompt_capsule,
)


class FallbackReference(BaseModel):
    """Detailed section to read when the capsule omits a required slot."""

    path: str
    section: str


class EvaluationCase(BaseModel):
    """Frozen task and its two required references."""

    repo: str
    task: str
    files: list[str]
    required: list[str]
    fallback: FallbackReference | None = None


class EvaluationFixture(BaseModel):
    """Versioned source inputs and labeled task cases."""

    revisions: dict[str, str]
    manifests: dict[str, list[CapsuleReference]]
    cases: list[EvaluationCase]


class EvaluationRow(BaseModel):
    """Static context size and presence of exact required text."""

    task: str
    repo: str
    before: int
    after: int
    reduction: float
    required_before: int
    required_after: int
    required_total: int


class EvaluationResult(BaseModel):
    """Measured result without claims about model behavior or cache hits."""

    fixture_sha256: str
    revisions: dict[str, str]
    rows: list[EvaluationRow]
    median_reduction: float
    required_before: int
    required_after: int
    required_total: int
    capsule_build_seconds: dict[str, float]
    scope: str = (
        "static selected source payloads only; no model behavior or provider cache measured"
    )


def _git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(["git", *args], cwd=root)


def _revisions(roots: dict[str, Path], fixture: EvaluationFixture) -> dict[str, str]:
    revisions: dict[str, str] = {}
    for name, root in roots.items():
        revision = _git(root, "rev-parse", fixture.revisions[name]).decode().strip()
        revisions[name] = revision
    return revisions


def _case_result(
    case: EvaluationCase,
    root: Path,
    revision: str,
    capsule: PromptCapsule,
    counter: TokenCounter,
) -> EvaluationRow:
    old = "\n\n".join(
        _git(root, "show", f"{revision}:{path}").decode() for path in case.files
    )
    new = capsule.text
    if case.fallback is not None:
        reference = case.fallback
        new += "\n\n" + extract_markdown_section(
            _git(root, "show", f"{revision}:{reference.path}"), reference.section
        )
    before, after = counter.count_tokens(old), counter.count_tokens(new)
    return EvaluationRow(
        task=case.task,
        repo=case.repo,
        before=before,
        after=after,
        reduction=1 - after / before,
        required_before=sum(phrase in old for phrase in case.required),
        required_after=sum(phrase in new for phrase in case.required),
        required_total=len(case.required),
    )


def _build_capsules(
    roots: dict[str, Path], revisions: dict[str, str], fixture: EvaluationFixture
) -> tuple[dict[str, PromptCapsule], dict[str, float]]:
    capsules: dict[str, PromptCapsule] = {}
    durations: dict[str, float] = {}
    for name, root in roots.items():
        start = time.perf_counter()
        capsules[name] = render_prompt_capsule(
            root,
            revisions[name],
            CapsuleManifest(slots=fixture.manifests[name]),
            CapsuleRequest(),
        )
        durations[name] = time.perf_counter() - start
    return capsules, durations


def evaluate(roots: dict[str, Path], fixture_path: Path) -> EvaluationResult:
    raw = fixture_path.read_bytes()
    fixture = EvaluationFixture.model_validate_json(raw)
    counter = TokenCounter()
    if counter.encoding is None:
        raise RuntimeError("Exact tokenizer required for evaluation")
    revisions = _revisions(roots, fixture)
    capsules, durations = _build_capsules(roots, revisions, fixture)
    rows = [
        _case_result(
            case, roots[case.repo], revisions[case.repo], capsules[case.repo], counter
        )
        for case in fixture.cases
    ]
    return EvaluationResult(
        fixture_sha256=hashlib.sha256(raw).hexdigest(),
        revisions=revisions,
        rows=rows,
        median_reduction=statistics.median(row.reduction for row in rows),
        required_before=sum(row.required_before for row in rows),
        required_after=sum(row.required_after for row in rows),
        required_total=sum(row.required_total for row in rows),
        capsule_build_seconds=durations,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--cortex-root", type=Path, required=True)
    _ = parser.add_argument("--other-root", type=Path)
    _ = parser.add_argument(
        "--fixture",
        type=Path,
        default=Path(__file__).resolve().parents[1]
        / "fixtures/prompt_capsule_eval.json",
    )
    args = parser.parse_args()
    fixture = Path(str(args.fixture))
    names = EvaluationFixture.model_validate_json(fixture.read_bytes()).revisions
    roots = {"Cortex": Path(str(args.cortex_root)).resolve()}
    if args.other_root:
        (other,) = set(names) - set(roots)
        roots[other] = Path(str(args.other_root)).resolve()
    print(evaluate(roots, fixture).model_dump_json(indent=2))


if __name__ == "__main__":
    main()
