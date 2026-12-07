# cspell:words collectionslib xctestplan
"""Exercise SwiftPM impact discovery and the ordinary Commit worker."""

import json
import logging
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from cortex.services.framework_adapters.base import CheckResult
from cortex.services.framework_adapters.base import TestResult as AdapterTestResult
from cortex.services.framework_adapters.swift_adapter import SwiftAdapter
from cortex.tools.execution import pre_commit_ordered as ordered
from cortex.tools.execution import pre_commit_worker
from cortex.tools.execution import swift_test_impact as impact
from cortex.tools.execution.pre_commit_final_tree import capture_staged_candidate
from cortex.tools.execution.pre_commit_process import build_worker_cmd


def _git(root: Path, *args: str) -> None:
    _ = subprocess.check_output(
        ["git", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", *args],
        cwd=root,
        stderr=subprocess.DEVNULL,
    )


def _write(root: Path, name: str, text: str = "// test fixture\n") -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    _ = path.write_text(text, encoding="utf-8")


def _stage(root: Path, name: str) -> None:
    _write(root, name, "// staged version\n")
    _git(root, "add", "--", name)


def _target(name: str, kind: str = "regular", **fields: object) -> dict[str, object]:
    return {
        "name": name,
        "type": kind,
        "dependencies": [],
        "resources": [],
        "exclude": [],
        **fields,
    }


_FIXTURE_DEPENDENCIES = [
    {
        "sourceControl": [
            {
                "identity": "collectionslib",
                "location": {"remote": [{"urlString": "https://example.com"}]},
            }
        ]
    }
]


def _manifest(*extra_targets: dict[str, object]) -> bytes:
    return json.dumps(
        {
            "dependencies": _FIXTURE_DEPENDENCIES,
            "targets": [
                _target("Core", sources=["Active"], exclude=["Active/generated"]),
                _target(
                    "Feature",
                    path="Modules/Feature",
                    dependencies=[{"byName": ["Core", {"platformNames": ["macos"]}]}],
                ),
                _target("CoreTests", "test", dependencies=[{"target": ["Core", None]}]),
                _target(
                    "FeatureTests",
                    "test",
                    dependencies=[
                        {"byName": ["Feature", None]},
                        {"product": ["Collections", "CollectionsLib", None, None]},
                    ],
                    resources=[{"path": "Fixtures"}],
                ),
                _target("OtherTests", "test"),
                _target("Support", path="Tests/Support"),
                _target("Generator", "plugin"),
                *extra_targets,
            ],
        }
    ).encode()


def make_swift_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Create a small staged-tree fixture with synthetic SwiftPM metadata."""
    root = tmp_path / "package"
    root.mkdir()
    _git(root, "init", "-q")
    _write(root, "Package.swift")
    _write(root, "Sources/Core/Active/Core.swift")
    _write(root, "Tests/FeatureTests/FeatureTests.swift")
    _git(root, "add", ".")
    _git(
        root,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.com",
        "commit",
        "-qm",
        "Fixture",
    )
    monkeypatch.setattr(impact, "_dump_package", MagicMock(return_value=_manifest()))
    return root


@pytest.fixture
def swift_package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    return make_swift_package(tmp_path, monkeypatch)


@pytest.mark.parametrize(
    ("path", "targets"),
    [
        ("Sources/Core/Active/Core.swift", ("CoreTests", "FeatureTests")),
        ("Modules/Feature/Feature.swift", ("FeatureTests",)),
        ("Tests/FeatureTests/FeatureTests.swift", ("FeatureTests",)),
        ("Tests/FeatureTests/Fixtures/field capture.json", ("FeatureTests",)),
    ],
)
def test_proposes_direct_and_transitive_targets(
    swift_package: Path, path: str, targets: tuple[str, ...]
) -> None:
    _stage(swift_package, path)

    result = impact.analyze_swift_test_impact(
        swift_package, capture_staged_candidate(swift_package)
    )

    assert result.scope == "affected"
    assert result.proposed_test_targets == targets
    assert result.total_test_targets == 3


@pytest.mark.parametrize(
    ("path", "reason"),
    [
        ("Package.swift", "project-configuration-or-root-input"),
        ("Package.resolved", "project-configuration-or-root-input"),
        ("Package@swift-6.3.swift", "project-configuration-or-root-input"),
        (".swiftpm/configuration/mirrors.json", "project-configuration-or-root-input"),
        (
            "Tests/FeatureTests/Fixtures/Swift.xctestplan",
            "project-configuration-or-root-input",
        ),
        ("Tests/Support/Common.swift", "shared-or-unknown-input"),
        ("Tests/SharedFixtures/shared.json", "shared-or-unknown-input"),
        ("Tests/FeatureTests/Unlisted.json", "shared-or-unknown-input"),
        ("Sources/Core/Excluded.swift", "shared-or-unknown-input"),
        ("Sources/Core/Active/generated/Generated.swift", "shared-or-unknown-input"),
        ("Plugins/Generator/plugin.swift", "shared-or-unknown-input"),
    ],
)
def test_shared_configuration_and_unknown_inputs_fall_back(
    swift_package: Path, path: str, reason: str
) -> None:
    _stage(swift_package, path)

    result = impact.analyze_swift_test_impact(
        swift_package, capture_staged_candidate(swift_package)
    )

    assert result.scope == "full"
    assert result.reason == reason
    assert result.proposed_test_targets == ()


def test_move_includes_old_and_new_paths(swift_package: Path) -> None:
    (swift_package / "Tests/OtherTests").mkdir()
    _git(
        swift_package,
        "mv",
        "Tests/FeatureTests/FeatureTests.swift",
        "Tests/OtherTests/FeatureTests.swift",
    )

    result = impact.analyze_swift_test_impact(
        swift_package, capture_staged_candidate(swift_package)
    )

    assert result.proposed_test_targets == ("FeatureTests", "OtherTests")


def test_symlink_input_proposes_full_suite(swift_package: Path) -> None:
    path = "Tests/FeatureTests/Link.swift"
    (swift_package / path).symlink_to("FeatureTests.swift")
    _git(swift_package, "add", "--", path)

    result = impact.analyze_swift_test_impact(
        swift_package, capture_staged_candidate(swift_package)
    )

    assert result.scope == "full"
    assert result.reason == "input-or-dependency-discovery-failed"


def test_unknown_dependency_proposes_full_suite(
    swift_package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stage(swift_package, "Modules/Feature/Feature.swift")
    invalid = _target("Unexpected", dependencies=[{"byName": ["Unknown", None]}])
    monkeypatch.setattr(
        impact, "_dump_package", MagicMock(return_value=_manifest(invalid))
    )

    result = impact.analyze_swift_test_impact(
        swift_package, capture_staged_candidate(swift_package)
    )

    assert result.scope == "full"
    assert result.reason == "input-or-dependency-discovery-failed"


def test_overlapping_target_paths_propose_full_suite(
    swift_package: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stage(swift_package, "Modules/Feature/Feature.swift")
    overlap = _target("Overlap", path="Modules")
    monkeypatch.setattr(
        impact, "_dump_package", MagicMock(return_value=_manifest(overlap))
    )

    result = impact.analyze_swift_test_impact(
        swift_package, capture_staged_candidate(swift_package)
    )

    assert result.scope == "full"
    assert result.reason == "shared-or-unknown-input"


def stub_ordered_swift_checks(root: Path, monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Stub unrelated worker stages while retaining test and Git orchestration."""
    adapter = MagicMock(spec=SwiftAdapter, project_root=root)
    adapter.has_package_swift.return_value = True
    result = CheckResult(check_type="fixture", success=True, output="")
    adapter.type_check.return_value = result
    for name in (
        "_format",
        "_script",
        "_lint",
        "_docs",
        "_parity",
        "execute_structural_quality",
    ):
        monkeypatch.setattr(ordered, name, MagicMock(return_value=result))
    ignored: list[str] = []
    for name, value in (
        ("worker_lease", nullcontext()),
        ("check_staged_gitignored", ignored),
        ("precommit_block_response", None),
        ("run_markdown_lint", {"status": "success", "files_with_errors": 0}),
        ("resolve_adapter_worker", (adapter, MagicMock(language="swift"))),
    ):
        monkeypatch.setattr(pre_commit_worker, name, MagicMock(return_value=value))
    return adapter


def _full_fixture_result() -> AdapterTestResult:
    return AdapterTestResult(
        success=True,
        tests_run=12,
        tests_passed=12,
        tests_failed=0,
        pass_rate=1.0,
        coverage=0.95,
        output="full suite",
        errors=[],
    )


@pytest.mark.parametrize("discovery_fails", [False, True])
def test_legacy_ordered_worker_keeps_full_suite_verification(
    swift_package: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    discovery_fails: bool,
) -> None:
    _stage(swift_package, "Modules/Feature/Feature.swift")
    adapter = stub_ordered_swift_checks(swift_package, monkeypatch)
    adapter.run_instrumented_selection.return_value = None
    adapter.run_tests.return_value = _full_fixture_result()
    if discovery_fails:
        timeout = subprocess.TimeoutExpired("swift", 15)
        monkeypatch.setattr(impact, "_dump_package", MagicMock(side_effect=timeout))
    output = swift_package.parent / "worker.json"
    command = build_worker_cmd(swift_package, output, [], 1234, 0.93, False, True)
    monkeypatch.setattr(sys, "argv", [*command[2:], "--ordered-gate", "commit"])

    with caplog.at_level(logging.INFO, logger=impact.__name__):
        pre_commit_worker.main()
    result = json.loads(output.read_text(encoding="utf-8"))["result"]

    assert result["full_suite_validated"] is True
    assert result["results"]["tests"]["tests_run"] == 12
    assert result["swift_test_impact"]["scope"] == (
        "full" if discovery_fails else "affected"
    )
    assert "Swift test impact for staged tree" in caplog.text
    adapter.run_instrumented_selection.assert_not_called()
    adapter.run_tests.assert_called_once()
    kwargs = adapter.run_tests.call_args.kwargs
    assert "test_filter" not in kwargs
    assert kwargs["timeout"] == 1234
    assert kwargs["coverage_threshold"] == 0.93
