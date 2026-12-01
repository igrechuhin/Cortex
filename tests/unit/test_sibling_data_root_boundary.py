"""Exercise Cortex's containment primitives with two independent fixture roots."""

# cspell:words ELOOP

import errno
import os
from pathlib import Path

import pytest

from cortex.core.input_validation import InputValidator
from cortex.tools.plans.completion_transaction_io import validate_contained_path


@pytest.fixture
def sibling_roots(tmp_path: Path) -> tuple[Path, Path]:
    """Give each root an identically named file with a distinct value."""
    project_root = tmp_path / "project"
    data_root = tmp_path / "data"
    project_root.mkdir()
    data_root.mkdir()
    _ = (project_root / "marker.txt").write_text("project", encoding="utf-8")
    _ = (data_root / "marker.txt").write_text("data", encoding="utf-8")
    return project_root, data_root


@pytest.mark.parametrize("root_index", (0, 1))
def test_sibling_containment_is_independent(
    sibling_roots: tuple[Path, Path], root_index: int
) -> None:
    chosen_root = sibling_roots[root_index]
    other_root = sibling_roots[1 - root_index]

    assert InputValidator.validate_path(chosen_root / "marker.txt", chosen_root)
    validate_contained_path(chosen_root / "marker.txt", chosen_root)

    with pytest.raises(ValueError, match="outside base directory"):
        _ = InputValidator.validate_path(other_root / "marker.txt", chosen_root)
    with pytest.raises(ValueError, match="escapes its allowed root"):
        validate_contained_path(other_root / "marker.txt", chosen_root)


@pytest.mark.parametrize("root_index", (0, 1))
def test_sibling_containment_rejects_relative_escapes(
    sibling_roots: tuple[Path, Path], root_index: int
) -> None:
    chosen_root = sibling_roots[root_index]
    other_root = sibling_roots[1 - root_index]
    path = chosen_root / ".." / other_root.name / "marker.txt"

    with pytest.raises(ValueError, match="outside base directory"):
        _ = InputValidator.validate_path(path, chosen_root)
    with pytest.raises(ValueError, match="escapes its allowed root"):
        validate_contained_path(path, chosen_root)


@pytest.mark.parametrize("root_index", (0, 1))
def test_sibling_containment_rejects_linked_directory(
    sibling_roots: tuple[Path, Path], root_index: int
) -> None:
    chosen_root = sibling_roots[root_index]
    other_root = sibling_roots[1 - root_index]
    link = chosen_root / "linked"
    link.symlink_to(other_root, target_is_directory=True)

    with pytest.raises(ValueError, match="outside base directory"):
        _ = InputValidator.validate_path(link / "marker.txt", chosen_root)
    with pytest.raises(ValueError, match="cannot contain symlinks"):
        validate_contained_path(link / "marker.txt", chosen_root)


@pytest.mark.skipif(
    os.open not in os.supports_dir_fd or not hasattr(os, "O_NOFOLLOW"),
    reason="requires descriptor-relative opens without following symbolic links",
)
def test_approved_descriptor_survives_pathname_replacement(
    sibling_roots: tuple[Path, Path],
) -> None:
    project_root, data_root = sibling_roots
    data_file = data_root / "marker.txt"
    validate_contained_path(data_file, data_root)

    directory_fd = os.open(data_root, os.O_RDONLY)
    try:
        file_fd = os.open(
            data_file.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory_fd
        )
        with os.fdopen(file_fd, "rb") as approved_file:
            _ = data_file.rename(data_root / "saved.txt")
            data_file.symlink_to(project_root / "marker.txt")

            assert approved_file.read() == b"data"
            with pytest.raises(OSError) as error:
                _ = os.open(
                    data_file.name, os.O_RDONLY | os.O_NOFOLLOW, dir_fd=directory_fd
                )
            assert error.value.errno == errno.ELOOP
    finally:
        os.close(directory_fd)
