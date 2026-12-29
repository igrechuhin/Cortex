"""Verify separate host actions and retained releases before a managed switch."""

from pathlib import Path
from uuid import uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, TypeAdapter

from cortex.core.operator_plan_holds import read_administrator_policy
from cortex.experience.decision_authority import DecisionDigest, decision_time
from cortex.experience.update_review import UpdateReason
from cortex.setup.plugin_inventory import PluginHost, PluginInventory, file_digest
from cortex.tools.execution.pre_commit_workspace import WorkspaceBusy, workspace_lease
from cortex.tools.session.runtime_capabilities import Revision

from .binding import policy_digest
from .checkout import pinned_source, target_pin
from .review import verify_approval
from .source import Deferred, Git, remote_revision
from .state import Installation, Release, ReviewCheckpoint

_POLICY = Path("/etc/cortex-update-prerequisites.json")


class _Evidence(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    project_root: str
    installation: str
    request_digest: DecisionDigest
    expires_at: AwareDatetime
    reviewed_pin: Revision
    managed_policy: DecisionDigest | None = None
    trusted: tuple[PluginHost, ...] = ()
    reinstalled: tuple[PluginHost, ...] = ()


def check_prerequisites(
    home: Path, state: Installation, review: ReviewCheckpoint
) -> None:
    change = review.proposal.difference
    try:
        rows = TypeAdapter(list[_Evidence]).validate_json(
            read_administrator_policy(_POLICY)
        )
        (row,) = (item for item in rows if item.request_digest == review.request_digest)
    except (ValueError, OSError) as exc:
        raise PermissionError("Host evidence unavailable") from exc
    if (
        row.project_root != str(state.source)
        or row.installation != str(home)
        or row.expires_at <= decision_time()
        or row.reviewed_pin != change.pin
    ):
        raise PermissionError("Unverified pin")
    if change.reason == UpdateReason.HOST and (
        not change.managed_policy
        or row.managed_policy != change.managed_policy
        or set(row.trusted) != set(PluginHost)
        or set(row.reinstalled) != set(PluginHost)
    ):
        raise PermissionError("Installation and trust required")


def check_authority(
    home: Path, state: Installation, review: ReviewCheckpoint, run: Git
) -> None:
    change = review.proposal.difference
    verify_approval(home, state, review)
    check_prerequisites(home, state, review)
    if (
        (home / "paused").exists()
        or state.checked_out != change.target
        or state.available != change.target
        or remote_revision(state.source, run) != change.target
        or target_pin(state.source, change.target, run) != change.pin
        or pinned_source(state.source, change.target, run) != change.pin
    ):
        raise PermissionError("Reviewed checkout required")


def check_release(
    state: Installation, review: ReviewCheckpoint, release: Release
) -> None:
    change = review.proposal.difference
    wheel = release.wheel
    if wheel.resolve() != wheel or wheel.parent.parent != state.bootstrap.parent:
        raise ValueError("Unexpected candidate location")
    inventory = PluginInventory.capture(state.source, wheel, state.directories)
    if (
        release.revision != change.target
        or inventory.revision != change.target
        or release.synapse != change.pin
        or inventory.synapse_revision != change.pin
        or release.build != inventory.build
        or release.checksum != inventory.wheel_digest
    ):
        raise ValueError("Changed candidate")
    package = wheel.parent / "package"
    expected = state.policy
    if change.reason == UpdateReason.HOST:
        if release != review.proposal.candidate or change.previous != state.policy:
            raise ValueError("Wrong host candidate")
        expected = change.proposed
        check_marketplaces(release, change.managed_policy)
    if policy_digest(package) != expected:
        raise ValueError("Changed policy")
    for host in PluginHost:
        inventory.check_bundle(host, package / host / "plugins/cortex")
        inventory.check_catalog(host, package / host)


def check_marketplaces(release: Release, expected: str | None) -> None:
    managed = release.wheel.parent / "managed"
    if managed.is_symlink() or policy_digest(managed) != expected:
        raise ValueError("Changed managed assets")
    for host in PluginHost:
        wheel = managed / host / "plugins/cortex/dist" / release.wheel.name
        if file_digest(wheel) != release.checksum:
            raise ValueError("Changed managed wheel")


def verify_pending(home: Path, state: Installation, release: Release, run: Git) -> None:
    review = state.review
    if not review or release != state.pending:
        raise ValueError("Missing managed review")
    try:
        with workspace_lease(state.source, uuid4().hex[:12]):
            check_release(state, review, release)
            check_authority(home, state, review, run)
    except WorkspaceBusy as exc:
        raise Deferred("checkout occupied by quality worker") from exc
