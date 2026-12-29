"""Check verdicts and diagnostics independent of the live protocol fixtures."""

import json
import shutil
from pathlib import Path
from unittest.mock import AsyncMock
from zipfile import ZipFile

import pytest

from cortex.setup import plugin_inventory, plugin_verification
from cortex.setup.plugin_inventory import (
    SCENARIOS,
    PluginHost,
    PluginInventory,
    WorkflowCheck,
    verify_scenarios,
)
from cortex.setup.plugin_launch import GeneratedServer
from cortex.setup.plugin_package import assemble
from cortex.setup.plugin_verification import (
    PluginVerdict,
    main,
    verify_distribution,
    verify_host,
)
from tests.helpers.plugin_sources import plugin_inputs


def _command(source: Path, wheel: Path, output: Path) -> list[str]:
    return [
        "plugin_verification",
        "--source",
        str(source),
        "--wheel",
        str(wheel),
        "--output",
        str(output),
    ]


async def _verified_probe(server: GeneratedServer, result: PluginVerdict) -> None:
    assert server.command == "uv"
    result.observed_build = result.expected_build
    result.healthy = result.compatible = True


def test_plugin_command_is_repeatable_and_rejects_installed_drift(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    synapse, wheel, docs = plugin_inputs(tmp_path, monkeypatch)
    output = tmp_path / "private-token"
    assemble(synapse, wheel, output, docs)
    args = _command(tmp_path, wheel, output)
    monkeypatch.setattr("sys.argv", args)
    monkeypatch.setattr(plugin_verification, "_probe", _verified_probe)

    assert main() == 0
    first = capsys.readouterr()
    assert main() == 0
    assert capsys.readouterr() == first
    assert [r["host"] for r in json.loads(first.out)] == ["claude", "codex"]
    assert "private-token" not in first.out and not first.err

    root = output / "codex/plugins/cortex"
    installed = shutil.copytree(root, tmp_path / "installed")
    args.extend(["--host", "codex", "--installed", str(installed)])
    assert main() == 0
    _ = capsys.readouterr()
    _ = (installed / "hooks/hooks.json").write_text("private-token")
    assert main() == 1
    failure = capsys.readouterr()
    assert "hooks/hooks.json" in failure.out
    assert "private-token" not in failure.out and not failure.err


def test_plugin_command_refuses_circular_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "output"
    args = _command(tmp_path, output / "private-token.whl", output)
    monkeypatch.setattr("sys.argv", args)
    with pytest.raises(SystemExit):
        _ = main()
    assert "independent assembly wheel" in capsys.readouterr().err

    args[4] = str(tmp_path / "private-token.whl")
    assert main() == 1
    assert "private-token" not in capsys.readouterr().out
    args.extend(["--installed", str(output)])
    with pytest.raises(SystemExit):
        _ = main()
    assert "requires --host" in capsys.readouterr().err


@pytest.mark.parametrize("fault", ["extra", "catalog", "link", "transport", "missing"])
async def test_before_launch_refusals_mask_private_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    synapse, wheel, docs = plugin_inputs(tmp_path, monkeypatch)
    inventory = PluginInventory.capture(tmp_path, wheel)
    output = tmp_path / "output"
    assemble(synapse, wheel, output, docs)
    market = output / "claude"
    plugin = market / "plugins/cortex"
    probe = AsyncMock(side_effect=ValueError("private-token"))
    monkeypatch.setattr(plugin_verification, "_probe", probe)
    if fault == "catalog":
        _ = (market / ".claude-plugin/marketplace.json").write_text("private-token")
    if fault == "extra":
        _ = (plugin / "private-token").write_text("extra")
    if fault == "link":
        (plugin / "private-token").symlink_to(wheel)
    if fault == "missing":
        _ = plugin.rename(market / "private-token")

    result = await verify_host(inventory, PluginHost.CLAUDE, market)

    assert not result.verified and result.issue
    assert "private-token" not in result.model_dump_json()
    assert result.package == result.launch == (fault == "transport")
    assert probe.await_count == int(fault == "transport")


async def test_plugin_distribution_refuses_an_ambiguous_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, wheel, _ = plugin_inputs(tmp_path, monkeypatch)
    inventory = PluginInventory.capture(tmp_path, wheel)

    with pytest.raises(ValueError, match="needs its host"):
        _ = await verify_distribution(inventory, tmp_path, installed=tmp_path)


def test_plugin_source_rejects_changed_pin_and_empty_scenario(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    synapse, wheel, _ = plugin_inputs(tmp_path, monkeypatch)

    def revision(cwd: Path, *args: str) -> bytes:
        return b"a" * 40 if cwd == synapse else b"b" * 40

    monkeypatch.setattr(plugin_inventory, "runtime_git", revision)
    with pytest.raises(ValueError, match="Synapse revision"):
        _ = PluginInventory.capture(tmp_path, wheel)

    monkeypatch.setitem(SCENARIOS, "plan", WorkflowCheck(prompt="plan.md"))
    with pytest.raises(ValueError, match="Empty workflow check"):
        verify_scenarios()


@pytest.mark.parametrize("fault", ["metadata", "name", "link", "source"])
def test_plugin_source_rejects_inconsistent_wheel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    _, wheel, _ = plugin_inputs(tmp_path, monkeypatch)
    if fault == "metadata":
        with ZipFile(wheel, "w") as archive:
            archive.writestr(
                "cortex-0.2.0.dist-info/METADATA", "Name: cortex\nVersion: 9\n"
            )
    if fault == "name":
        wheel = wheel.rename(tmp_path / "cortex-0.1.0-py3-none-any.whl")
    if fault == "link":
        target = wheel.rename(tmp_path / "copy")
        wheel.symlink_to(target)
    if fault == "source":
        (tmp_path / "src/cortex/__init__.py").unlink()

    with pytest.raises(ValueError):
        _ = PluginInventory.capture(tmp_path, wheel)
