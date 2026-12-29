"""Prove both fresh plugin commands against their actual stdio runtime."""

from pathlib import Path
from tempfile import TemporaryFile
from unittest.mock import patch

import pytest
from mcp import StdioServerParameters

from cortex.core.workflow_entries import PACKAGE_ENV
from cortex.setup import plugin_verification
from cortex.setup.plugin_inventory import PluginHost, PluginInventory
from cortex.setup.plugin_verification import verify_host
from tests.helpers.real_plugin_fixture import build_real_plugin
from tests.helpers.uv_test_state import owned_uv_state


def _assert_probe_environment(
    parameters: StdioServerParameters, root: Path, host: PluginHost
) -> None:
    environment = parameters.env
    assert environment is not None
    # BELIEF: The disposable verifier preserves the generated package location
    # while using its own home and storage paths.
    assert environment[PACKAGE_ENV] == (
        str(root.resolve()) if host is PluginHost.CLAUDE else root.resolve().as_uri()
    )
    home = Path(environment["HOME"])
    assert Path(environment["UV_CACHE_DIR"]).is_relative_to(home)
    assert Path(environment["UV_TOOL_DIR"]).is_relative_to(home)


@pytest.mark.integration
@pytest.mark.timeout(160)
@pytest.mark.parametrize("host", list(PluginHost))
async def test_plugin_verification_over_generated_stdio(
    host: PluginHost, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkout = Path(__file__).resolve().parents[2]
    sentinel = tmp_path / "private-token"
    sentinel.mkdir()
    _ = (sentinel / "settings.json").write_text("untouched")
    for name in ("CODEX_HOME", "CLAUDE_CONFIG_DIR"):
        monkeypatch.setenv(name, str(sentinel))

    with owned_uv_state(tmp_path) as state, TemporaryFile(mode="w+") as stderr:
        plugin = build_real_plugin(state, host, stderr)
        (wheel,) = (state.base / "built-wheel").glob("*.whl")
        inventory = PluginInventory.capture(checkout, wheel, state.directories())
        market = plugin.root.parents[1]
        with patch.object(
            plugin_verification, "stdio_client", wraps=plugin_verification.stdio_client
        ) as launch:
            result = await verify_host(inventory, host, market)
        # BELIEF: The verifier launches exactly the checked command via stdio.
        _assert_probe_environment(launch.call_args.args[0], plugin.root, host)
        assert result.verified, result
        assert result.observed_build == inventory.build
        assert result.package and result.launch and result.healthy and result.compatible
        assert "private-token" not in result.model_dump_json()
        assert not (tmp_path / "UV_MUST_NOT_RUN").exists()

    assert not state.base.exists()
    assert list(sentinel.iterdir()) == [sentinel / "settings.json"]
    assert (sentinel / "settings.json").read_text() == "untouched"
