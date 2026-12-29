"""Build, verify and stage a fresh distribution. Never promote from Git alone."""

import asyncio
import os
import subprocess
from collections.abc import Callable
from pathlib import Path
from tempfile import mkdtemp
from uuid import uuid4
from zipfile import BadZipFile

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.experience.update_review import (
    UpdateDifference,
    UpdateReason,
    affected_assets,
)
from cortex.experience.workflow_identity import digest
from cortex.setup.plugin_inventory import PluginHost, PluginInventory
from cortex.setup.plugin_package import assemble
from cortex.setup.plugin_verification import PluginVerdict, verify_distribution
from cortex.tools.execution.pre_commit_workspace import WorkspaceBusy, workspace_lease

from .binding import policy_assets, prepare_marketplaces
from .checkout import advance_source, pinned_source
from .source import Deferred, Git, ReviewRequired, remote_revision
from .state import Installation, Proposal, Release

type Build = Callable[[Path, Path], Path]


def _build_environment() -> dict[str, str]:
    environment = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("GIT_", "PYTHON", "CORTEX_"))
    }
    environment.update(
        CORTEX_SKIP_SYNAPSE_UPDATE="1", GIT_TERMINAL_PROMPT="0", UV_NO_CONFIG="1"
    )
    return environment


def build_candidate(source: Path, destination: Path) -> Path:
    # AI: The existing non-mutating local check target runs in the bound checkout.
    environment = _build_environment()
    steps = (
        (["make", "check"], 1200, "Cortex checks failed"),
        (
            ["uv", "build", "--wheel", "--out-dir", str(destination)],
            180,
            "wheel build failed",
        ),
    )
    for command, deadline, failure in steps:
        try:
            _ = subprocess.run(
                command,
                cwd=source,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=deadline,
                check=True,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise Deferred(failure) from error
    (wheel,) = destination.glob("cortex-*.whl")
    return wheel


def verify_results(inventory: PluginInventory, verdicts: list[PluginVerdict]) -> None:
    if len(verdicts) != len(PluginHost) or {v.host for v in verdicts} != set(
        PluginHost
    ):
        raise Deferred("incomplete host verification")
    for result in verdicts:
        if not (
            result.verified
            and result.inventory == inventory.fingerprint()
            and result.revision == inventory.revision
            and result.synapse_revision == inventory.synapse_revision
            and result.expected_build == inventory.build
        ):
            raise Deferred("plugin verification failed")


def _sealed_wheel(wheel: Path, inventory: PluginInventory) -> Release:
    wheel.chmod(0o400)
    return Release(
        wheel=wheel,
        checksum=inventory.wheel_digest,
        revision=inventory.revision,
        build=inventory.build,
        synapse=inventory.synapse_revision,
    )


def _assemble_candidate(
    state: Installation, target: str, run: Git, build: Build
) -> Release:
    source = state.source
    pin = pinned_source(source, target, run)
    directory = Path(mkdtemp(prefix=target + "-", dir=state.bootstrap.parent))
    wheel = build(source, directory)
    inventory = PluginInventory.capture(source, wheel, state.directories)
    if inventory.revision != target or inventory.synapse_revision != pin:
        raise Deferred("wrong candidate revision")
    output = directory / "package"
    synapse = get_cortex_path(source, CortexResourceType.SYNAPSE)
    assemble(synapse, wheel, output, source / "docs", uv_directories=state.directories)
    verify_results(inventory, asyncio.run(verify_distribution(inventory, output)))
    if PluginInventory.capture(source, wheel, state.directories) != inventory:
        raise Deferred("build inputs changed")
    if (
        remote_revision(source, run) != target
        or pinned_source(source, target, run) != pin
    ):
        raise Deferred("source moved during verification")
    return check_policy(state, _sealed_wheel(wheel, inventory), output)


def check_policy(state: Installation, release: Release, output: Path) -> Release:
    assets = policy_assets(output)
    proposed = digest(assets)
    if state.review or proposed != state.policy:
        release = release.model_copy(update={"requires_review": True})
    if proposed == state.policy:
        return release
    if not release.revision or not release.synapse:
        raise ValueError("Missing release identity")
    difference = UpdateDifference(
        reason=UpdateReason.HOST,
        target=release.revision,
        checkout=release.revision,
        pin=release.synapse,
        previous=state.policy,
        proposed=proposed,
        affected=affected_assets(state.policy_assets, assets),
        managed_policy=prepare_marketplaces(state, output),
    )
    raise ReviewRequired(
        "host review and reinstall required",
        Proposal(difference=difference, candidate=release),
    )


def stage_candidate(
    state: Installation, target: str, run: Git, build: Build = build_candidate
) -> None:
    if (state.bootstrap.parent / "paused").exists():
        raise Deferred("paused")
    advance_source(state, target, run)
    try:
        with workspace_lease(state.source, uuid4().hex[:12]):
            candidate = _assemble_candidate(state, target, run, build)
    except WorkspaceBusy as error:
        raise Deferred("checkout occupied by quality worker") from error
    except (BadZipFile, ValueError, OSError, subprocess.SubprocessError) as error:
        raise Deferred("candidate inventory failed") from error
    state.pending = candidate
    state.outcome = "awaiting new connection"
