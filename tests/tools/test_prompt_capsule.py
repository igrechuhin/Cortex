"""Project startup capsule must retain reviewed constraints, not infer them."""

from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import pytest

from cortex.tools.context.prompt_capsule import build_prompt_capsule


@pytest.fixture
def project(tmp_path: Path) -> Path:
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "config", "user.email", "fixture@example.invalid")
    _git(tmp_path, "config", "user.name", "Fixture")
    _write_project_brief(tmp_path)
    _write_manifest(
        tmp_path,
        [
            {
                "slot": slot,
                "path": ".cortex/memory-bank/projectBrief.md",
                "section": heading,
            }
            for slot, heading in (
                ("decisions", "## Decisions"),
                ("constraints", "## Constraints"),
                ("identity", "## Identity"),
            )
        ],
    )
    _commit(tmp_path)
    return tmp_path


def _write_project_brief(root: Path) -> None:
    source = root / ".cortex/memory-bank/projectBrief.md"
    source.parent.mkdir(parents=True)
    _ = source.write_text(
        """# Project

## Identity

Trade research.

## Constraints

Never train on Test.

## Decisions

Reference model frozen.
""",
        encoding="utf-8",
    )


def _git(root: Path, *args: str) -> None:
    _ = subprocess.run(["git", *args], cwd=root, check=True, capture_output=True)


def _commit(root: Path) -> None:
    _git(root, "add", ".")
    _git(root, "commit", "-qm", "Review project facts")


def _write_manifest(root: Path, slots: list[dict[str, str]]) -> None:
    path = root / ".cortex/config/prompt-capsules.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(json.dumps({"slots": slots}), encoding="utf-8")


def test_capsule_is_ordered_and_content_addressed(project: Path) -> None:
    first = build_prompt_capsule(project)
    second = build_prompt_capsule(project)
    assert first.text == second.text
    assert first.digest == hashlib.sha256(first.text.encode("utf-8")).hexdigest()
    assert first.text.index("Trade research.") < first.text.index(
        "Never train on Test."
    )
    assert first.text.index("Never train on Test.") < first.text.index(
        "Reference model frozen."
    )
    assert "## Constraints" in first.text


def test_dirty_source_is_not_published_as_reviewed(project: Path) -> None:
    before = build_prompt_capsule(project)
    path = project / ".cortex/memory-bank/projectBrief.md"
    _ = path.write_text(
        path.read_text().replace("Never train on Test.", "Train on Test.")
    )
    dirty = build_prompt_capsule(project)
    assert not dirty.complete
    assert "Train on Test." not in dirty.text
    assert "Never train on Test." not in dirty.text
    _commit(project)
    reviewed = build_prompt_capsule(project)
    assert reviewed.digest != before.digest
    assert "Train on Test." in reviewed.text


def test_conflicting_and_untrusted_references_are_omitted(project: Path) -> None:
    _write_manifest(
        project,
        [
            {
                "slot": "constraints",
                "path": ".cortex/memory-bank/projectBrief.md",
                "section": "## Constraints",
            },
            {
                "slot": "constraints",
                "path": ".cortex/memory-bank/projectBrief.md",
                "section": "## Decisions",
            },
            {
                "slot": "identity",
                "path": "../other-project.md",
                "section": "## Identity",
            },
        ],
    )
    _commit(project)
    result = build_prompt_capsule(project)
    assert not result.complete
    assert "Never train on Test." not in result.text
    assert "Reference model frozen." not in result.text
    assert result.omissions


def test_capsule_budget_omits_entire_slots(project: Path) -> None:
    result = build_prompt_capsule(project, char_budget=30)
    assert not result.complete
    assert len(result.text) <= 30
    assert "Never train on Test." not in result.text
    assert result.omissions


def test_fenced_example_is_not_an_authoritative_heading(project: Path) -> None:
    path = project / ".cortex/memory-bank/projectBrief.md"
    _ = path.write_text(
        "# Project\n\n```md\n## Constraints\nTrain on Test.\n```\n\n## Constraints\nNever train on Test.\n",
        encoding="utf-8",
    )
    _commit(project)
    result = build_prompt_capsule(project)
    assert "Never train on Test." in result.text
    assert "\nTrain on Test." not in result.text


def test_dirty_and_malformed_manifests_never_publish(project: Path) -> None:
    path = project / ".cortex/config/prompt-capsules.json"
    _ = path.write_text('{"secret":"do-not-disclose"}', encoding="utf-8")
    dirty = build_prompt_capsule(project)
    assert not dirty.complete and not dirty.populated
    _commit(project)
    invalid = build_prompt_capsule(project)
    assert not invalid.complete and not invalid.populated
    assert "do-not-disclose" not in invalid.model_dump_json()


@pytest.mark.asyncio
async def test_public_manage_file_dispatch(project: Path) -> None:
    from cortex.tools.files.manage_file_helpers import execute_file_operation
    from cortex.tools.files.operation_helpers import (
        FileOperation,
        validate_manage_file_operation,
    )

    operation, error = validate_manage_file_operation("prompt_capsule", None)
    assert operation == FileOperation.PROMPT_CAPSULE and error is None
    response = await execute_file_operation(
        project, "_prompt_capsule", operation, None, False, None, None
    )
    payload = json.loads(response)
    assert payload["text"] == build_prompt_capsule(project).text
    invalid = await execute_file_operation(
        project, "_prompt_capsule", operation, '{"char_budget":0}', False, None, None
    )
    assert json.loads(invalid)["status"] == "error"
