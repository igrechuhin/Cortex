# cspell:words TINVEST
"""Check the protected SwiftPM Commit path without invoking real services."""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

from cortex.config.swift_parallel_config import SwiftProtectedRunConfig
from cortex.services.framework_adapters import swift_partition_mixin
from cortex.services.framework_adapters.swift_adapter import SwiftAdapter
from cortex.services.framework_adapters.swift_protected_run import SwiftProtectedRun


def isolate_run_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    run = tmp_path / "run"
    run.mkdir()

    def run_directory(**_: object) -> Path:
        return run

    monkeypatch.setattr(
        "cortex.services.framework_adapters.swift_protected_run.mkdtemp",
        run_directory,
    )
    return run


def test_native_test_environment_uses_only_disposable_credentials_and_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "TradeWing"
    root.mkdir()
    monkeypatch.setenv("TINVEST_SANDBOX_TOKEN", "fixture-only")
    monkeypatch.setenv("HTTPS_PROXY", "http://localhost:65534")
    monkeypatch.setenv("SWIFT_TEST_ALLOW_METAL", "1")
    _ = isolate_run_directory(tmp_path, monkeypatch)
    guard = SwiftProtectedRun.prepare(
        root,
        SwiftProtectedRunConfig(
            data_environment="TRADEWING_DATA_DIR",
            settings_environment="TRADEWING_SECRETS_FILE",
            blocked_paths=("Data",),
            read_only_paths=("../TradeWing_Data",),
        ),
    )
    worker = tmp_path / "worker"
    worker.mkdir()
    env = guard.environment({"CORTEX_SWIFT_TEST_WORKER_ROOT": str(worker)})
    assert Path(env["TRADEWING_DATA_DIR"]) == worker / "data"
    assert Path(env["TRADEWING_SECRETS_FILE"]).is_file()
    assert env["CI"] == env["SWIFT_TEST_ALLOW_METAL"] == "1"
    assert not {"HTTPS_PROXY", "TINVEST_SANDBOX_TOKEN"}.intersection(env)
    assert str(root / "Data") in guard.rules
    assert str(tmp_path / "TradeWing_Data") in guard.rules


def test_invalid_parallel_policy_blocks_commit_before_stock_runner(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ = (tmp_path / "Package.swift").touch()
    config = tmp_path / ".cortex" / "config"
    config.mkdir(parents=True)
    _ = (config / "swift_parallel.json").write_text("invalid", encoding="utf-8")
    monkeypatch.setattr(
        swift_partition_mixin, "sys", SimpleNamespace(platform="darwin")
    )
    monkeypatch.setattr(swift_partition_mixin.platform, "machine", lambda: "arm64")
    adapter = SwiftAdapter(str(tmp_path))

    def forbidden_stock(*_: object, **__: object) -> None:
        pytest.fail("Enabled parallel mode must not fall back to stock SwiftPM")

    monkeypatch.setattr(adapter, "_run_tests_with_logging", forbidden_stock)
    result = adapter.run_tests()
    assert not result.success
    assert "Cannot prepare the SwiftPM partition" in result.output


def test_discovery_keeps_exclusive_metal_environment(tmp_path: Path) -> None:
    config = SwiftProtectedRunConfig(
        data_environment="PRODUCT_DATA",
        settings_environment="PRODUCT_SETTINGS",
        blocked_paths=("Data",),
    )
    guard = SwiftProtectedRun(
        tmp_path, tmp_path, config, "", "", {"SWIFT_TEST_ALLOW_METAL": "1"}
    )
    env = guard.environment({"LLVM_PROFILE_FILE": os.devnull})
    assert env["LLVM_PROFILE_FILE"] == os.devnull
    assert env["SWIFT_TEST_ALLOW_METAL"] == "1"
    assert "MLX_DISABLE_METAL" not in env
