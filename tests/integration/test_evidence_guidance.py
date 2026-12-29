"""Exercise the registered Synapse guidance with the real hybrid rule selector."""

from pathlib import Path

import pytest

from cortex.core.file_system import FileSystemManager
from cortex.core.metadata_index import MetadataIndex
from cortex.core.token_counter import TokenCounter
from cortex.optimization.models import RulesResultModel
from cortex.optimization.rules_manager import RulesManager
from cortex.rules.synapse_manager import SynapseManager
from tests.integration.conftest import repo_root, synapse_path

# cspell:words demolab
RESEARCH = "bounded-external-research.mdc"
VISUALIZATION = "evidence-visualization.mdc"
DASHBOARD = "operational-dashboard.mdc"
GUIDANCE = {RESEARCH, VISUALIZATION, DASHBOARD}


async def test_manifest_registers_optional_guidance_once() -> None:
    # Arrange
    synapse = SynapseManager(repo_root(), auto_sync=False)

    # Act
    registered = await synapse.load_category("general")
    selected = [rule for rule in registered if rule.file in GUIDANCE]

    # Assert
    assert sorted(rule.file for rule in selected) == sorted(GUIDANCE)
    for rule in selected:
        assert rule.keywords
        assert "alwaysApply: false" in rule.content
        assert "google-gemini/demolab" in rule.content
        assert "spawn" not in rule.content.lower()
        assert "GEMINI_API_KEY" not in rule.content
    research = next(rule.content for rule in selected if rule.file == RESEARCH)
    assert "authorizes delegation" in research
    assert all(owner in research for owner in ("`ask`", "`ingest`", "`explore`"))


@pytest.mark.parametrize(
    ("task", "expected"),
    [
        ("Compare primary sources in a broad external research survey", RESEARCH),
        (
            "Visualize verified evidence in a chart with units and coverage",
            VISUALIZATION,
        ),
        ("Chart existing Val-only series", VISUALIZATION),
        ("Inspect operational dashboard status, freshness and failures", DASHBOARD),
        ("Answer a simple wiki-only question", None),
        ("What does our wiki say about the release process?", None),
        ("Show the roadmap", None),
        ("What is the current time?", None),
        ("Refactor the Python date parser", None),
        ("Fix a failed test", None),
        ("Check the status of the project", None),
    ],
)
async def test_scoped_guidance_through_hybrid_selection(
    task: str, expected: str | None
) -> None:
    # Arrange
    root = repo_root()
    manager = RulesManager(
        root,
        FileSystemManager(root),
        MetadataIndex(root),
        TokenCounter(),
        rules_folder=(synapse_path() / "rules").relative_to(root).as_posix(),
        synapse_manager=SynapseManager(root, auto_sync=False),
    )
    _ = await manager.index_rules()

    # Act
    result = RulesResultModel.model_validate(await manager.get_relevant_rules(task))
    delivered = result.generic_rules + result.language_rules + result.local_rules

    # Assert
    assert result.total_tokens <= 5000
    assert {Path(rule.file).name for rule in delivered} & GUIDANCE == (
        {expected} if expected else set()
    )
    if expected:
        shared = [r for r in delivered if r.source == "shared" and r.file == expected]
        assert len(shared) == 1
        path = synapse_path() / "rules" / "general" / expected
        assert shared[0].content == path.read_text(encoding="utf-8")
