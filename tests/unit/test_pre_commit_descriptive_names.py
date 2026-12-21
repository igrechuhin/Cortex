"""Exercise the naming gate with real candidate inputs and worker dispatch."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.tools.execution.pre_commit_descriptive_names import check_descriptive_names
from cortex.tools.execution.pre_commit_ordered import OrderedGate
from cortex.tools.execution.pre_commit_workspace import inherited_lease, workspace_lease


def _git(root: Path, *args: str) -> None:
    _ = subprocess.run(
        [
            "git",
            "-c",
            "user.name=Test Author",
            "-c",
            "user.email=author@example.test",
            "-c",
            "commit.gpgSign=false",
            "-c",
            "core.hooksPath=/dev/null",
            *args,
        ],
        cwd=root,
        check=True,
        capture_output=True,
    )


def _write(root: Path, relative: str, source: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(source, encoding="utf-8")


@pytest.fixture
def project(tmp_path: Path) -> Path:
    _git(tmp_path, "init")
    _write(tmp_path, ".gitignore", "Ignored.swift\n")
    _write(tmp_path, "Legacy.swift", "struct TW05LegacySource {}\n")
    _write(tmp_path, "photos.py", "class PhotoSource:\n    pass\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-m", "Record naming baseline")
    return tmp_path


def _run_naming_worker(project: Path, ordered: OrderedGate | None) -> dict[str, object]:
    result_path = project / "worker-result.json"
    args = [
        sys.executable,
        "-m",
        "cortex.tools.execution.pre_commit_worker",
        "--project-root",
        str(project),
        "--result-file",
        str(result_path),
        "--quality-gate",
    ]
    if ordered is not None:
        args.extend(["--ordered-gate", ordered.value])
    with workspace_lease(project, "001122334455"):
        descriptors, lease_env = inherited_lease(project)
        _ = subprocess.run(
            args,
            cwd=project,
            env={**os.environ, **lease_env},
            pass_fds=descriptors,
            start_new_session=True,
            timeout=30,
            check=True,
            capture_output=True,
        )
    return cast(dict[str, object], json.loads(result_path.read_text(encoding="utf-8")))


@pytest.mark.timeout(40)
@pytest.mark.parametrize("ordered", [None, OrderedGate.COMMIT])
def test_descriptive_names_blocks_both_swift_examples_at_worker_dispatch(
    project: Path, ordered: OrderedGate | None
) -> None:
    _write(
        project,
        "TW05PhotosSource.swift",
        "struct TW05PhotosSource {}\nclass TW05PhotosBrokerArchive {}\n",
    )
    if ordered is OrderedGate.COMMIT:
        _git(project, "add", ".")

    envelope = _run_naming_worker(project, ordered)

    assert "markdown_result" not in envelope
    result = envelope["result"]
    assert isinstance(result, dict)
    assert result["success"] is False
    assert result["first_blocking_check"] == "descriptive_names"
    diagnostics = json.dumps(result)
    assert "TW05PhotosSource.swift:1: 'TW05PhotosSource'" in diagnostics
    assert "TW05PhotosSource.swift:2: 'TW05PhotosBrokerArchive'" in diagnostics
    assert "TW05PhotosSource.swift: 'TW05PhotosSource.swift'" in diagnostics


def test_descriptive_names_recognizes_names_only_in_the_selected_candidate(
    project: Path,
) -> None:
    path = project / "Sources.swift"
    _write(project, path.name, "struct PhotoSource {}\n")
    _git(project, "add", path.name)
    _ = path.write_text("struct TW05PhotosSource {}\n", encoding="utf-8")
    _write(project, "Ignored.swift", "struct TW05IgnoredType {}\n")

    staged = check_descriptive_names(project, staged=True)
    working = check_descriptive_names(project, staged=False)

    assert staged.success
    assert not working.success
    assert len(working.errors) == 1
    assert "TW05PhotosSource" in working.errors[0]


def test_descriptive_names_preserves_moved_legacy_names_and_domain_spelling(
    project: Path,
) -> None:
    _ = (project / "Legacy.swift").rename(project / "LegacySources.swift")
    _write(
        project,
        "LegacySources.swift",
        """struct TW05LegacySource { let count = 1 }
struct PhotosBrokerArchive {}
struct ISO8601Parser {}
struct SP500PriceFeed {}
struct PhotosSchemaV2 {}
struct TW2026Index {}
""",
    )
    _write(project, "TaskPriority.swift", "struct TaskPriority {}\n")

    result = check_descriptive_names(project, staged=False)

    assert result.success, result.errors


def test_descriptive_names_rejects_renamed_filenames_and_python_declarations(
    project: Path,
) -> None:
    _ = (project / "photos.py").rename(project / "sprint_14_photos.py")
    _write(
        project,
        "sprint_14_photos.py",
        "class PhotoSource:\n    pass\n\ndef experiment_14_import():\n    return None\n",
    )
    _git(project, "add", "-A")

    result = check_descriptive_names(project, staged=True)

    assert len(result.errors) == 2
    assert "sprint_14_photos.py: 'sprint_14_photos.py'" in result.errors[0]
    assert "sprint_14_photos.py:4: 'experiment_14_import'" in result.errors[1]


def test_descriptive_names_skips_comments_literals_and_imports(project: Path) -> None:
    _write(
        project,
        "PhotosSource.swift",
        r'''// class TW05Comment {}
/* /* actor TW05NestedComment {} */ struct TW05Comment {} */
import struct Vendor.TW05External
let sample = """
struct TW05Literal {}
"""
let raw = #"struct TW05Raw {}"#
let interpolated = "demo \(display("struct TW05Interpolation {}"))"
let regex = #/struct TW05ExtendedRegex/#
let pattern = /struct TW05Regex/
struct PhotosSource {}
''',
    )
    _write(
        project,
        "photos.py",
        """# class Task13Comment: ...
sample = '''class Sprint12Example: ...'''
class PhotoSource:
    pass
""",
    )

    result = check_descriptive_names(project, staged=False)

    assert result.success, result.errors


def test_descriptive_names_exact_contract_exceptions_follow_selected_candidate(
    project: Path,
) -> None:
    path = "TW05VendorContract.swift"
    _write(project, path, "struct TW05VendorContract {}\n")
    _git(project, "add", path)
    config = (
        (get_cortex_path(project, CortexResourceType.CONFIG) / "descriptive-names.json")
        .relative_to(project)
        .as_posix()
    )
    exceptions = [
        {"path": path, "name": name, "source": "Vendor ABI specification, field 4"}
        for name in [path, "TW05VendorContract"]
    ]
    _write(project, config, json.dumps(exceptions))
    assert check_descriptive_names(project, staged=False).success
    assert len(check_descriptive_names(project, staged=True).errors) == 2
    _git(project, "add", config)
    assert check_descriptive_names(project, staged=True).success

    _write(project, "PhotoSource.swift", "struct TW05VendorContract {}\n")

    result = check_descriptive_names(project, staged=False)

    assert len(result.errors) == 1
    assert "PhotoSource.swift:1:" in result.errors[0]


def test_descriptive_names_rejects_an_exception_without_a_source(project: Path) -> None:
    config = get_cortex_path(project, CortexResourceType.CONFIG)
    config.mkdir(parents=True)
    _ = (config / "descriptive-names.json").write_text(
        '[{"path": "Sources.swift", "name": "TW05Source", "source": " "}]',
        encoding="utf-8",
    )

    result = check_descriptive_names(project, staged=False)

    assert not result.success
    assert "array of path, name, and source" in result.errors[0]


@pytest.mark.parametrize("staged", [False, True])
def test_descriptive_names_checks_initial_candidate(
    tmp_path: Path, staged: bool
) -> None:
    _git(tmp_path, "init")
    _write(tmp_path, "Photos.swift", "struct TW05PhotosSource {}\n")
    _git(tmp_path, "add", ".")

    result = check_descriptive_names(tmp_path, staged=staged)

    assert not result.success
    assert "TW05PhotosSource" in result.errors[0]
