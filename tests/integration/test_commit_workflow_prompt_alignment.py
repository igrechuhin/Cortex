"""
Integration tests for commit workflow prompt-model alignment.

Verifies that the commit pipeline (orchestrator) contains
required quality gates, tooling references, and workflow guidance.

Tests check the native prompt contract and the implementation prompt guidance.
"""

from pathlib import Path

import pytest

from tests.integration.conftest import synapse_path


def _commit_prompt_path() -> Path:
    """Return path to commit prompt under .cortex/synapse/prompts/."""
    return synapse_path() / "prompts" / "commit.md"


def _read_commit_pipeline_content() -> str:
    """Read commit pipeline content (orchestrator prompt only).

    All commit phases run inline in the orchestrator since simplification.
    """
    prompt = _commit_prompt_path()
    if prompt.exists():
        return prompt.read_text()
    return ""


def _implement_prompt_path() -> Path:
    """Return path to implement prompt."""
    return synapse_path() / "prompts" / "do.md"


def _read_implement_pipeline_content() -> str:
    """Read implement prompt + implement-code agent."""
    parts: list[str] = []
    prompt = _implement_prompt_path()
    if prompt.exists():
        parts.append(prompt.read_text())
    code_agent = synapse_path() / "claude-agents" / "implement-code.md"
    if code_agent.exists():
        parts.append(code_agent.read_text())
    return "\n".join(parts)


class TestCommitPipelineAlignment:
    """Assert both public prompts rely on the same exact staged tree proof."""

    @pytest.fixture
    def pipeline_content(self) -> str:
        return _read_commit_pipeline_content()

    def test_native_preparation_precedes_proof(self, pipeline_content: str) -> None:
        names = (
            "Preparation",
            "Stage Candidate",
            "Ordered Pass",
            "First Blocker Repair",
            "Cleanup",
        )
        offsets = [pipeline_content.index(f"## {name}\n") for name in names]
        assert offsets == sorted(offsets)
        assert 'session(operation="checkpoint")' in pipeline_content
        assert "snapshot_ref" in pipeline_content
        assert "git add -A" in pipeline_content
        assert "Cortex runtime databases stay local" in pipeline_content
        assert "credentials" in pipeline_content
        assert "submodule" in pipeline_content

    def test_native_worker_verifies_and_commits_the_prepared_candidate(
        self, pipeline_content: str
    ) -> None:
        ordered = pipeline_content.split("## Ordered Pass", 1)[1].split(
            "## First Blocker Repair", 1
        )[0]
        assert 'gate_intent: "run-ordered-commit"' in ordered
        assert "commit_message" in ordered and "candidate_tree" in ordered
        assert "resume the same commit run" in ordered
        assert "same worker verifies the candidate again" in ordered
        assert "commit_sha" in ordered and "committed_tree" in ordered
        assert "configured timeout and thresholds" in ordered

    def test_native_repair_restarts_at_the_first_check(
        self, pipeline_content: str
    ) -> None:
        repair = pipeline_content.split("## First Blocker Repair", 1)[1].split(
            "## Commit", 1
        )[0]
        assert "first_blocking_check" in repair
        assert "at most three ordered pass attempts" in repair
        assert "from the first check" in repair
        assert "repeated tree" in repair

    def test_native_publication_needs_separate_authorization(
        self, pipeline_content: str
    ) -> None:
        assert "Publishing is a separate" in pipeline_content
        assert "needs explicit authorization" in pipeline_content
        assert "git push" not in pipeline_content


class TestImplementPromptRefactoringGuidance:
    """Assert implement prompt contains refactoring guidance."""

    @pytest.fixture
    def implement_prompt_content(self) -> str:
        """Read implement prompt + all implement claude-agents content."""
        content = _read_implement_pipeline_content()
        if not content.strip():
            pytest.skip(
                "Implement pipeline files not found (ref: cleanup-skipped-legacy-tests)"
            )
        return content

    def test_implement_prompt_contains_incremental_validation(
        self, implement_prompt_content: str
    ) -> None:
        """Implement prompt advises incremental validation."""
        assert "incremental" in implement_prompt_content.lower()
        assert "refactor" in implement_prompt_content.lower()

    def test_implement_prompt_contains_duplicate_detection(
        self, implement_prompt_content: str
    ) -> None:
        """Implement prompt advises duplicate detection."""
        assert "duplicate" in implement_prompt_content.lower()
        assert "helper" in implement_prompt_content.lower()

    def test_implement_prompt_contains_duplicate_definition_search(
        self, implement_prompt_content: str
    ) -> None:
        """Implement prompt requires searching for definitions."""
        lower = implement_prompt_content.lower()
        assert "duplicate-definition" in lower or "duplicate" in lower
        assert "definitions" in lower
