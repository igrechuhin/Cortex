"""Regression coverage for document-relative roadmap links."""

from pathlib import Path

import pytest

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.validation.roadmap_sync import validate_roadmap_sync


def _project_with_roadmap(location: Path, destination: str) -> tuple[Path, str]:
    project = location / "project"
    memory_bank = get_cortex_path(project, CortexResourceType.MEMORY_BANK)
    memory_bank.mkdir(parents=True)
    roadmap = f"## Historical Decisions\n\n[Research dossier]({destination})\n"
    _ = (memory_bank / "roadmap.md").write_text(roadmap, encoding="utf-8")
    return project, roadmap


def _write_document(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text("# Research dossier\n", encoding="utf-8")


def test_markdown_link_resolves_existing_sibling_document(tmp_path: Path) -> None:
    project, roadmap = _project_with_roadmap(
        tmp_path, "../../../project_data/DOSSIER.md"
    )
    _write_document(tmp_path / "project_data" / "DOSSIER.md")

    result = validate_roadmap_sync(project, roadmap)

    assert result.valid
    assert result.invalid_references == []
    assert result.warnings == []


def test_missing_sibling_does_not_resolve_to_same_path_in_project(
    tmp_path: Path,
) -> None:
    destination = "../../../project_data/DOSSIER.md"
    project, roadmap = _project_with_roadmap(tmp_path, destination)
    _write_document(project / "project_data" / "DOSSIER.md")

    result = validate_roadmap_sync(project, roadmap)

    assert not result.valid
    assert [reference.file_path for reference in result.invalid_references] == [
        destination,
    ]


@pytest.mark.parametrize("via_symlink", [False, True])
def test_markdown_reference_cannot_escape_sibling_boundary(
    tmp_path: Path, *, via_symlink: bool
) -> None:
    workspace = tmp_path / "workspace"
    outside = tmp_path / "outside" / "DOSSIER.md"
    _write_document(outside)
    destination = "../../../../outside/DOSSIER.md"
    if via_symlink:
        link = workspace / "project_data" / "DOSSIER.md"
        link.parent.mkdir(parents=True)
        link.symlink_to(outside)
        destination = "../../../project_data/DOSSIER.md"
    project, roadmap = _project_with_roadmap(workspace, destination)

    result = validate_roadmap_sync(project, roadmap)

    assert not result.valid
    assert len(result.invalid_references) == 1


def test_sibling_line_reference_does_not_open_document(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = "../../../project_data/DOSSIER.md:4"
    project, roadmap = _project_with_roadmap(tmp_path, destination)
    _write_document(tmp_path / "project_data" / "DOSSIER.md")

    def fail_if_opened(path: Path, *, encoding: str) -> str:
        raise AssertionError(
            f"Read {path} using {encoding} during existence validation"
        )

    monkeypatch.setattr(Path, "read_text", fail_if_opened)

    result = validate_roadmap_sync(project, roadmap)

    assert result.valid
    assert len(result.warnings) == 1
    assert "outside the project" in result.warnings[0]
