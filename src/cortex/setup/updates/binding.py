"""Build fresh managed marketplaces without writing any host configuration."""

import json
import shlex
import shutil
from pathlib import Path
from zipfile import ZipFile

from cortex.core.workflow_entries import PACKAGE_ENV
from cortex.experience.workflow_identity import digest
from cortex.setup.plugin_inventory import PluginHost, file_digest
from cortex.setup.plugin_launch import McpConfiguration, read_plugin_launch
from cortex.setup.plugin_package import manifest_files, workflow_package_reference
from cortex.setup.uv_launch import UvLaunchDirectories, launch_directories

from .source import Git, check_source, git
from .state import Installation, Release


def policy_assets(package: Path) -> dict[str, str]:
    # AI: A runtime switch cannot refresh cached skills, hooks or host manifests.
    assets: dict[str, str] = {}
    for path in sorted(package.rglob("*")):
        if path.is_symlink():
            raise ValueError("Linked plugin file")
        if path.is_file() and path.suffix == ".whl":
            # AI: A change to startup code needs host review even with identical hook text.
            with ZipFile(path) as archive:
                for member in (
                    "cortex/setup/plugin_start.py",
                    "cortex/setup/plugin_package.py",
                ):
                    if member in archive.namelist():
                        assets[f"{path.relative_to(package)}/{member}"] = digest(
                            archive.read(member).hex()
                        )
        elif path.is_file():
            relative = path.relative_to(package).as_posix()
            body = path.read_bytes()
            if path.name in (".mcp.json", "hooks.json"):
                root = package / relative.split("/")[0] / "plugins/cortex"
                body = body.replace(root.as_uri().encode(), b"<root>")
            assets[relative] = digest(body.hex())
    return assets


def policy_digest(package: Path) -> str:
    return digest(policy_assets(package))


def _legacy(package: Path, host: PluginHost) -> tuple[Path, UvLaunchDirectories | None]:
    root = package / host / "plugins/cortex"
    (wheel,) = (root / "dist").glob("cortex-*.whl")
    server, _ = read_plugin_launch(root)
    cache = server.env.get("UV_CACHE_DIR")
    tools = server.env.get("UV_TOOL_DIR")
    dirs = launch_directories(
        Path(cache) if cache else None, Path(tools) if tools else None
    )
    version = wheel.name.split("-")[1]
    for name, expected in manifest_files(root, host, wheel, version, dirs).items():
        if name == ".mcp.json" and PACKAGE_ENV not in server.env:
            # AI: Only the previous fixed launcher omitted this key. Compare
            # the complete original JSON, including any unrecognized fields.
            previous = McpConfiguration.model_validate(expected)
            # BELIEF: The generated manifest always contains the Cortex server.
            _ = previous.servers["cortex"].env.pop(PACKAGE_ENV)
            expected = previous.model_dump(by_alias=True)
        if json.loads((root / name).read_bytes()) != expected:
            raise ValueError("Review custom plugin settings before enrollment")
    return wheel, dirs


def _hook_command(
    installation: Installation, command: list[str], host: PluginHost
) -> str:
    dirs = installation.directories
    prefix = dirs.hook_prefix() if dirs else ""
    return prefix + shlex.join(
        [
            "env",
            "UV_NO_CONFIG=1",
            "CORTEX_SKIP_SYNAPSE_UPDATE=1",
            "uv",
            *command,
            "start",
            host,
        ]
    )


def _launcher(
    home: Path, installation: Installation, host: PluginHost, package: Path
) -> None:
    root = package / host / "plugins/cortex"
    server, startup = read_plugin_launch(root)
    command = [
        "tool",
        "run",
        "--from",
        installation.bootstrap.as_uri(),
        "python",
        "-I",
        "-m",
        "cortex.setup.updates",
        "--home",
        str(home),
    ]
    server.args = [*command, "serve", host]
    server.env[PACKAGE_ENV] = workflow_package_reference(root, host)
    server.env.update(UV_NO_CONFIG="1", CORTEX_SKIP_SYNAPSE_UPDATE="1")
    mcp = {"mcpServers": {"cortex": server.model_dump()}}
    _ = (root / ".mcp.json").write_text(json.dumps(mcp, indent=2) + "\n")
    hooks = root / "hooks/hooks.json"
    hook = _hook_command(installation, command, host)
    body = hooks.read_text().replace(json.dumps(startup.command), json.dumps(hook))
    _ = hooks.write_text(body)
    if read_plugin_launch(root)[1].command != hook:
        raise ValueError("Cannot bind startup command")


def _check_binding(home: Path, source: Path, package: Path) -> None:
    if (
        not home.is_absolute()
        or home.resolve() != home
        or any(home.is_relative_to(root) for root in (source, package))
    ):
        raise ValueError("Choose a private absolute directory outside the inputs")


def bind_installation(
    home: Path, source: Path, package: Path, bootstrap: Path, run: Git = git
) -> Installation:
    """Capture the working wheel, including when Codex uses an absolute URI."""
    source, package = source.resolve(strict=True), package.resolve(strict=True)
    _check_binding(home, source, package)
    check_source(source, run)
    with ZipFile(bootstrap) as archive:
        _ = archive.getinfo("cortex/setup/updates/__main__.py")
    wheel, dirs = _legacy(package, PluginHost.CODEX)
    other, settings = _legacy(package, PluginHost.CLAUDE)
    if file_digest(wheel) != file_digest(other) or dirs != settings:
        raise ValueError("Hosts must agree on the working Cortex package")
    assets = policy_assets(package)
    home.mkdir(mode=0o700)
    stable = shutil.copy2(bootstrap, home / bootstrap.name)
    _ = shutil.copytree(package, home / "marketplaces")
    working = home / "marketplaces" / wheel.relative_to(package)
    installation = Installation(
        source=source,
        bootstrap=Path(stable),
        directories=dirs,
        policy=digest(assets),
        policy_assets=assets,
        active=Release(wheel=working, checksum=file_digest(wheel)),
    )
    for host in PluginHost:
        _launcher(home, installation, host, home / "marketplaces")
    installation.save(home)
    return installation


def prepare_marketplaces(installation: Installation, output: Path) -> str:
    # AI: Offer installable packages without touching the installed marketplaces.
    home = installation.bootstrap.parent
    ready = output.parent / "managed"
    _ = shutil.copytree(output, ready)
    for host in PluginHost:
        _launcher(home, installation, host, ready)
    return policy_digest(ready)
