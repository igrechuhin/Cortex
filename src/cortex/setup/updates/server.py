"""Bind the loaded runtime to the exact release selected by the trusted launcher."""

import sys
from pathlib import Path

from cortex.setup.plugin_server import main
from cortex.tools.session.runtime_build import LOADED_BUILD

from . import deployment
from .state import Installation


def run_installed(home: Path, revision: str) -> None:
    state = Installation.read(home)
    for release in (state.active, state.pending, state.previous):
        if release and release.revision == revision and release.build == LOADED_BUILD:
            deployment.current = (home, release)
            main()
            return
    raise ValueError("Loaded build does not match the installation")


if __name__ == "__main__":
    run_installed(Path(sys.argv[1]), sys.argv[2])
