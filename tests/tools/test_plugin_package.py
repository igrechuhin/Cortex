"""Fresh assembly must not modify a user's install or canonical sources."""

import shlex
import shutil
from pathlib import Path
from zipfile import ZipFile

import pytest

from cortex.setup import uv_launch
from cortex.setup.plugin_inventory import (
    SCENARIOS,
    PluginHost,
    PluginInventory,
    verify_scenarios,
)
from cortex.setup.plugin_launch import checked_launch, read_plugin_launch
from cortex.setup.plugin_package import WORKFLOWS, assemble, main
from cortex.setup.uv_launch import UvLaunchDirectories, launch_directories
from tests.helpers.plugin_sources import plugin_inputs, plugin_sources


@pytest.mark.parametrize("name", sorted(WORKFLOWS))
def test_workflow_requires_its_own_check(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    verify_scenarios()
    monkeypatch.delitem(SCENARIOS, name)
    with pytest.raises(ValueError, match=f"check: {name}"):
        verify_scenarios()


@pytest.mark.parametrize("host", list(PluginHost))
@pytest.mark.parametrize(
    "asset",
    [
        "synapse/prompts/plan.md",
        "skills/do/SKILL.md",
        "docs/guides/synapse-final-report-templates.md",
        ".mcp.json",
        "hooks/hooks.json",
        ".{host}-plugin/plugin.json",
        "dist/{wheel}",
    ],
)
def test_inventory_detects_independent_fault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host: PluginHost, asset: str
) -> None:
    synapse, wheel, docs = plugin_inputs(tmp_path, monkeypatch)
    inventory = PluginInventory.capture(tmp_path, wheel)
    assert inventory.revision == "f" * 40
    assert inventory.synapse_revision == "d" * 40
    assert (
        inventory.fingerprint()
        == PluginInventory.capture(tmp_path, wheel).fingerprint()
    )
    output = tmp_path / "generated"
    assemble(synapse, wheel, output, docs)
    root = output / host / "plugins/cortex"
    inventory.check_catalog(host, output / host)
    inventory.check_bundle(host, root)

    relative = asset.format(host=host, wheel=wheel.name)
    (root / relative).unlink()

    with pytest.raises(ValueError, match="bundle mismatch") as error:
        inventory.check_bundle(host, root)
    assert relative in str(error.value)
    _ = (root / relative).write_bytes(b"substitute")
    with pytest.raises(ValueError, match="bundle mismatch"):
        inventory.check_bundle(host, root)


def test_inventory_rejects_stale_and_incomplete_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, wheel, _ = plugin_inputs(tmp_path, monkeypatch)
    package = tmp_path / "src/cortex"
    _ = (package / "runtime.py").write_bytes(b"new")
    with pytest.raises(ValueError, match="Missing wheel file: runtime.py"):
        _ = PluginInventory.capture(tmp_path, wheel)
    with ZipFile(wheel, "a") as archive:
        archive.writestr("cortex/runtime.py", b"old")
    with pytest.raises(ValueError, match="Unexpected wheel contents"):
        _ = PluginInventory.capture(tmp_path, wheel)


def test_assembly_preserves_existing_settings_and_state(tmp_path: Path) -> None:
    synapse, wheel, docs = plugin_sources(tmp_path)
    install = tmp_path / "user config"
    install.mkdir()
    settings = install / "settings.json"
    _ = settings.write_text('{"unrelated": true}')
    state = install / "session.json"
    _ = state.write_text('{"history": [1]}')

    with pytest.raises(FileExistsError):
        assemble(synapse, wheel, install, docs)

    assert settings.read_text() == '{"unrelated": true}'
    assert state.read_text() == '{"history": [1]}'
    assert not (install / "claude").exists()


def test_packages_retain_canonical_procedure_and_referenced_assets(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    synapse, wheel, docs = plugin_sources(tmp_path)
    output = tmp_path / "fresh packages"

    options = {"synapse": synapse, "wheel": wheel, "docs": docs, "output": output}
    argv = ["plugin_package"]
    for key, value in options.items():
        argv.extend([f"--{key}", str(value)])
    monkeypatch.setattr("sys.argv", argv)
    main()

    for host in ("claude", "codex"):
        root = output / host / "plugins/cortex"
        for name, filename in WORKFLOWS.items():
            skill = (root / "skills" / name / "SKILL.md").read_text()
            assert "load_dependencies" in skill
            assert skill.endswith((synapse / "prompts" / filename).read_text())
        assert (root / "dist" / wheel.name).read_bytes() == wheel.read_bytes()
        assert (
            root / "docs/guides/synapse-final-report-templates.md"
        ).read_bytes() == (
            docs / "guides/synapse-final-report-templates.md"
        ).read_bytes()


def test_generated_do_skill_fails_closed_on_opaque_agent_handles(
    tmp_path: Path,
) -> None:
    synapse, wheel, docs = plugin_sources(tmp_path)
    canonical = (
        Path(__file__).parents[2] / ".cortex" / "synapse" / "prompts" / WORKFLOWS["do"]
    ).read_text(encoding="utf-8")
    _ = (synapse / "prompts" / WORKFLOWS["do"]).write_text(canonical, encoding="utf-8")
    output = tmp_path / "packages"

    assemble(synapse, wheel, output, docs)

    for host in ("claude", "codex"):
        skill = (output / host / "plugins/cortex/skills/do/SKILL.md").read_text(
            encoding="utf-8"
        )
        assert "const result = await agent(instruction, options)" in skill
        assert "await handle.wait(600)" in skill
        assert "opaque handles can serialize as\n`{}`" in skill
        assert "launch once with the native spawn tool" in skill
        assert "wait again\n" in skill
        assert "for the same ID or report it pending" in skill
        assert "Do not spawn a replacement or advance." in skill
        assert "**same host call**" not in skill
        assert "SUBAGENT_HANDLE_INVALID" in skill
        assert "SUBAGENT_HANDLE_UNRECOVERABLE" in skill
        assert "wait([" not in skill


def test_codex_commit_skill_carries_same_turn_continuation(tmp_path: Path) -> None:
    synapse, wheel, docs = plugin_sources(tmp_path)
    commit_prompt = Path(__file__).parents[2] / ".cortex/synapse/prompts/commit.md"
    _ = (synapse / "prompts" / WORKFLOWS["commit"]).write_bytes(
        commit_prompt.read_bytes()
    )
    output = tmp_path / "packages"

    assemble(synapse, wheel, output, docs)

    skill = (output / "codex/plugins/cortex/skills/commit/SKILL.md").read_text()
    assert "With explicit `all`" in skill
    assert "default to the staged candidate" in skill
    assert "without waiting for a user message" in skill
    assert "Keep polling the existing job" in skill
    assert "Allow at most three ordered pass attempts" in skill
    assert "Never substitute a shell commit" in skill


@pytest.mark.parametrize("missing", ["wheel_metadata", "prompt", "report_template"])
def test_incomplete_inputs_leave_no_partial_package(
    tmp_path: Path, missing: str
) -> None:
    synapse, wheel, docs = plugin_sources(tmp_path)
    output = tmp_path / "not-created"
    if missing == "wheel_metadata":
        with ZipFile(wheel, "w") as archive:
            archive.writestr("foreign-1.dist-info/METADATA", "Version: 1\n")
    elif missing == "prompt":
        (synapse / "prompts/plan.md").unlink()
    else:
        (docs / "guides/synapse-final-report-templates.md").unlink()

    with pytest.raises(ValueError):
        assemble(synapse, wheel, output, docs)

    assert not output.exists()


def test_uv_launch_defaults_preserve_existing_commands(tmp_path: Path) -> None:
    synapse, wheel, docs = plugin_sources(tmp_path)
    output = tmp_path / "legacy"
    assemble(synapse, wheel, output, docs)
    assert launch_directories(None, None) is None
    for host in ("claude", "codex"):
        server, hook = read_plugin_launch(output / host / "plugins/cortex")
        assert server.command == "uv"
        assert server.env == {
            "CORTEX_NATIVE_WORKFLOWS": "1",
            "CORTEX_WORKFLOW_PACKAGE": (
                "${CLAUDE_PLUGIN_ROOT}"
                if host == "claude"
                else (output / host / "plugins/cortex").resolve().as_uri()
            ),
        }
        assert hook.command.startswith("uv tool run --from ")
        assert hook.timeout == 15


def test_explicit_uv_paths_match_mcp_and_quoted_startup(tmp_path: Path) -> None:
    synapse, wheel, docs = plugin_sources(tmp_path)
    output = tmp_path / "new plugin ; $(literal)"
    selected = UvLaunchDirectories(
        cache_dir=tmp_path / "cache space ; $(literal) 'quote'",
        tool_dir=tmp_path / "tools space & `literal`",
    )
    assemble(synapse, wheel, output, docs, uv_directories=selected)
    for host in ("claude", "codex"):
        server, hook = read_plugin_launch(output / host / "plugins/cortex")
        tokens = shlex.split(hook.command)
        assert tokens[:3] == [
            "env",
            *[f"{key}={value}" for key, value in selected.environment().items()],
        ]
        assert tokens[3:6] == ["uv", "tool", "run"]
        for key, value in selected.environment().items():
            assert server.env[key] == value
        root = output / host / "plugins/cortex"
        wheel_source = (root / "dist" / wheel.name).resolve().as_uri()
        assert "%3B" in wheel_source
        assert server.args[3] == wheel_source
        assert tokens[tokens.index("--from") + 1] == wheel_source
    assert not selected.cache_dir.exists() and not selected.tool_dir.exists()


@pytest.mark.parametrize(
    "invalid",
    ["relative/path", "/", "/tmp/../escape", "/tmp/new\nline", "/tmp/null\0byte"],
)
def test_invalid_uv_paths_fail_without_output(tmp_path: Path, invalid: str) -> None:
    output = tmp_path / "not-created"
    with pytest.raises(ValueError):
        directories = UvLaunchDirectories.model_validate(
            {"cache_dir": invalid, "tool_dir": tmp_path / "tools"}
        )
        synapse, wheel, docs = plugin_sources(tmp_path)
        assemble(synapse, wheel, output, docs, uv_directories=directories)
    assert not output.exists()


@pytest.mark.parametrize(
    "cache,tools",
    [
        (None, "/tmp/tools"),
        ("/tmp/cache", None),
        ("/tmp/state", "/tmp/state"),
        ("/tmp/state", "/tmp/state/tools"),
    ],
)
def test_incomplete_or_overlapping_uv_directories_rejected(
    cache: str | None, tools: str | None
) -> None:
    with pytest.raises(ValueError):
        _ = launch_directories(
            Path(cache) if cache else None, Path(tools) if tools else None
        )


def test_opt_in_posix_contract_rejects_unsupported_platform(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(uv_launch, "POSIX_LAUNCH_SUPPORTED", False)
    with pytest.raises(ValueError, match="POSIX"):
        _ = UvLaunchDirectories(
            cache_dir=tmp_path / "cache", tool_dir=tmp_path / "tools"
        )


def test_partial_cli_uv_pair_creates_no_output(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    synapse, wheel, docs = plugin_sources(tmp_path)
    output = tmp_path / "not-created"
    monkeypatch.setattr(
        "sys.argv",
        [
            "plugin_package",
            "--synapse",
            str(synapse),
            "--wheel",
            str(wheel),
            "--docs",
            str(docs),
            "--output",
            str(output),
            "--uv-cache-dir",
            str(tmp_path / "cache"),
        ],
    )
    with pytest.raises(ValueError, match="both"):
        main()
    assert not output.exists()


@pytest.mark.parametrize("host", list(PluginHost))
@pytest.mark.parametrize("location", ["plain output", "escaped ; #%? 'directory'"])
def test_installed_launch_resolves_actual_wheel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host: PluginHost, location: str
) -> None:
    synapse, wheel, docs = plugin_inputs(tmp_path, monkeypatch)
    inventory = PluginInventory.capture(tmp_path, wheel)
    output = tmp_path / location
    assemble(synapse, wheel, output, docs)
    original = output / host / "plugins/cortex"
    installed = shutil.copytree(original, tmp_path / "installed cache")

    server = checked_launch(inventory, host, original, installed)
    # BELIEF: The host expands Claude's environment independently of the wheel URI.
    assert server.env["CORTEX_WORKFLOW_PACKAGE"] == (
        str(installed.resolve())
        if host is PluginHost.CLAUDE
        else original.resolve().as_uri()
    )
    outside = original / "dist" / wheel.name
    bundled = installed / "dist" / wheel.name
    absolute = host is PluginHost.CODEX or ";" in location
    assert server.args[3] == (outside.as_uri() if absolute else str(bundled))
    with ZipFile(outside, "a") as archive:
        archive.writestr("cortex/stale.py", b"stale")

    if absolute:
        with pytest.raises(ValueError, match="launch wheel differs"):
            _ = checked_launch(inventory, host, original, installed)
    else:
        assert checked_launch(inventory, host, original, installed) == server
    assert bundled.read_bytes() == wheel.read_bytes()


@pytest.mark.parametrize("name", ["hooks/hooks.json", ".mcp.json"])
def test_swapping_only_one_reference_invalidates_package(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    synapse, wheel, docs = plugin_inputs(tmp_path, monkeypatch)
    inventory = PluginInventory.capture(tmp_path, wheel)
    output = tmp_path / "dist"
    assemble(synapse, wheel, output, docs)
    root = output / "codex/plugins/cortex"
    target = root / name
    original = (root / "dist" / wheel.name).as_uri()
    _ = target.write_text(target.read_text().replace(original, wheel.as_uri()))

    with pytest.raises(ValueError, match="bundle mismatch"):
        _ = checked_launch(inventory, PluginHost.CODEX, root)
