"""Manage Cortex using a stable bootstrap independent of the active wheel."""

import argparse
import asyncio
import os
from pathlib import Path

from cortex.setup.plugin_inventory import PluginHost
from cortex.tools.session.update_status import UpdateStatus

from .binding import bind_installation
from .candidate import stage_candidate
from .scheduler import run_update, trigger_check
from .state import Installation, set_paused
from .transport import launch_command, serve_managed


def parse_command(arguments: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--home", required=True, type=Path)
    commands = parser.add_subparsers(dest="action", required=True)
    setup = commands.add_parser("setup")
    for argument in ("--source", "--package", "--bootstrap"):
        _ = setup.add_argument(argument, type=Path, required=True)
    for action in ("check", "pause", "resume", "status"):
        _ = commands.add_parser(action)
    for action in ("serve", "start"):
        command = commands.add_parser(action)
        _ = command.add_argument("host", choices=list(PluginHost))
    return parser.parse_args(arguments)


def update_cli(arguments: list[str] | None = None) -> None:
    args = parse_command(arguments)
    # BELIEF: All entry points require an installation directory, never a consumer project.
    home: Path = args.home
    if not home.is_absolute():
        raise ValueError("Use an absolute installation path")
    if args.action == "setup":
        _ = bind_installation(home, args.source, args.package, args.bootstrap)
    elif args.action == "check":
        run_update(home, stage_candidate)
    elif args.action == "serve":
        trigger_check(home)
        asyncio.run(serve_managed(home))
    elif args.action == "start":
        command = launch_command(Installation.read(home).active, args.host)
        os.execvp(command[0], command)
    elif args.action in {"pause", "resume"}:
        set_paused(home, args.action == "pause")
    else:
        print(UpdateStatus.capture(home).model_dump_json())


if __name__ == "__main__":
    update_cli()
