"""Small, independently controlled assembly inputs for plugin checks."""

from pathlib import Path
from zipfile import ZipFile

import pytest

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.setup import plugin_inventory
from cortex.setup.plugin_package import WORKFLOWS


def plugin_sources(tmp_path: Path) -> tuple[Path, Path, Path]:
    synapse = tmp_path / "canonical synapse"
    (synapse / "prompts").mkdir(parents=True)
    for filename in WORKFLOWS.values():
        _ = (synapse / "prompts" / filename).write_text(
            f"# Canonical {filename}\nDo not invent workflow steps.\n"
        )
    docs = tmp_path / "docs"
    (docs / "guides").mkdir(parents=True)
    _ = (docs / "guides/synapse-final-report-templates.md").write_text("# Reports\n")
    wheel = tmp_path / "cortex-0.2.0-py3-none-any.whl"
    with ZipFile(wheel, "w") as archive:
        archive.writestr(
            "cortex-0.2.0.dist-info/METADATA", "Name: cortex\nVersion: 0.2.0\n"
        )
    return synapse, wheel, docs


def plugin_inputs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, Path, Path]:
    synapse, wheel, docs = plugin_sources(tmp_path)
    root = get_cortex_path(tmp_path, CortexResourceType.SYNAPSE)
    root.parent.mkdir(exist_ok=True)
    _ = synapse.rename(root)
    package = tmp_path / "src/cortex"
    package.mkdir(parents=True)
    _ = (package / "__init__.py").write_bytes(b"original")
    _ = (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "cortex"\nversion = "0.2.0"\n'
    )
    with ZipFile(wheel, "a") as archive:
        archive.writestr("cortex/__init__.py", b"original")

    def revision(cwd: Path, *args: str) -> bytes:
        assert args[:2] == ("rev-parse", "--verify")
        return b"f" * 40 if cwd == tmp_path and args[-1] == "HEAD" else b"d" * 40

    monkeypatch.setattr(plugin_inventory, "runtime_git", revision)
    return root, wheel, docs


def generated_workflow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, host: str
) -> Path:
    from cortex.setup.plugin_launch import read_plugin_launch
    from cortex.setup.plugin_package import assemble

    synapse, wheel, docs = plugin_sources(tmp_path)
    output = tmp_path / "packages"
    assemble(synapse, wheel, output, docs)
    package = output / host / "plugins/cortex"
    server, _ = read_plugin_launch(package)
    for key, value in server.env.items():
        monkeypatch.setenv(key, value.replace("${CLAUDE_PLUGIN_ROOT}", str(package)))
    return package
