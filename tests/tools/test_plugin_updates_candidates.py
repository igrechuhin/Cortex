"""Negative candidate checks and retries with a current checkout."""

import asyncio
import shutil
from collections.abc import Awaitable, Callable
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

import pytest

from cortex.setup.plugin_inventory import PluginHost, PluginInventory, file_digest
from cortex.setup.plugin_verification import PluginVerdict, initial_verdict
from cortex.setup.updates.activation import open_release
from cortex.setup.updates.binding import policy_digest
from cortex.setup.updates.candidate import build_candidate, stage_candidate
from cortex.setup.updates.scheduler import run_update
from cortex.setup.updates.source import Deferred, Git
from cortex.setup.updates.state import Installation, set_paused
from cortex.tools.session.update_status import UpdateStatus
from tests.tools.test_plugin_updates import Setup
from tests.tools.test_plugin_updates_launch import connect_release


@pytest.fixture(name="setup")
def installation_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Setup:
    return Setup(tmp_path.resolve(), monkeypatch)


def fake_build(source: Path, directory: Path) -> Path:
    (wheel,) = source.glob("*.whl")
    return Path(shutil.copy2(wheel, directory / wheel.name))


async def verified_hosts(
    inventory: PluginInventory, output: Path
) -> list[PluginVerdict]:
    results: list[PluginVerdict] = []
    for host in PluginHost:
        inventory.check_bundle(host, output / host / "plugins/cortex")
        result = initial_verdict(inventory, host)
        result.package = result.launch = result.healthy = result.compatible = True
        result.observed_build = inventory.build
        results.append(result)
    return results


def stage_test_candidate(state: Installation, revision: str, run: Git) -> None:
    stage_candidate(state, revision, run, fake_build)


def test_plugin_updates_check_then_build(setup: Setup) -> None:
    with patch("subprocess.run") as process:
        assert build_candidate(setup.source, setup.source) == setup.wheel
    assert [call.args[0][:2] for call in process.call_args_list] == [
        ["make", "check"],
        ["uv", "build"],
    ]
    for call in process.call_args_list:
        assert call.kwargs["cwd"] == setup.source
        assert call.kwargs["timeout"] > 0
        assert call.kwargs["env"]["CORTEX_SKIP_SYNAPSE_UPDATE"] == "1"
    with (
        patch("subprocess.run", side_effect=OSError()),
        pytest.raises(Deferred, match="checks failed"),
    ):
        _ = build_candidate(setup.source, setup.source)


@pytest.mark.parametrize(
    "fault", ["wheel", "revision", "incomplete", "runtime", "inputs", "main", "review"]
)
def test_plugin_updates_reject_and_rebuild(setup: Setup, fault: str) -> None:
    initial = setup.bind()
    state = initial.model_copy()
    state.checked_out = setup.git.head

    def build(source: Path, directory: Path) -> Path:
        wheel = fake_build(source, directory)
        if fault == "wheel":
            _ = wheel.write_bytes(b"stale")
        return wheel

    if fault == "revision":
        setup.git.new_pin = setup.git.pin = "1" * 40
    with patch(
        "cortex.setup.updates.candidate.verify_distribution",
        side_effect=verifier(setup, fault),
    ):
        with pytest.raises(Deferred):
            stage_candidate(state, setup.git.remote, setup.git, build)

    assert state.active == initial.active and state.pending is None
    assert setup.git.head == state.checked_out
    assert len([args for args in setup.git.calls if "merge" in args]) == 1
    retry_candidate(setup, state)
    pending = state.model_copy().pending
    assert pending is not None
    assert pending.revision == setup.git.head
    assert pending.checksum == file_digest(setup.wheel)
    assert pending.synapse == setup.git.pin
    assert len([args for args in setup.git.calls if "merge" in args]) == 1


def verifier(
    setup: Setup, fault: str
) -> Callable[[PluginInventory, Path], Awaitable[list[PluginVerdict]]]:
    async def simulate(inventory: PluginInventory, output: Path) -> list[PluginVerdict]:
        results = await verified_hosts(inventory, output)
        if fault == "runtime":
            results[0].compatible = False
        if fault == "inputs":
            _ = (setup.synapse / "late").write_text("changed")
        if fault == "main":
            setup.git.remote = "2" * 40
        if fault == "review":
            _ = (output / "claude/plugins/cortex/hooks/hooks.json").write_text("{}")
        return results[:1] if fault == "incomplete" else results

    return simulate


def retry_candidate(setup: Setup, state: Installation) -> None:
    setup.git.remote = setup.git.head
    setup.git.new_pin = setup.git.pin = "d" * 40
    (setup.synapse / "late").unlink(missing_ok=True)
    with patch("cortex.setup.updates.candidate.verify_distribution", verified_hosts):
        stage_test_candidate(state, setup.git.remote, setup.git)


def test_plugin_updates_two_automatic_cycles(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = setup.bind()

    def revision(root: Path, *args: str) -> bytes:
        return (
            setup.git.head
            if root == setup.source and args[-1] == "HEAD"
            else setup.git.pin
        ).encode()

    monkeypatch.setattr("cortex.setup.plugin_inventory.runtime_git", revision)
    monkeypatch.setattr(
        "cortex.setup.updates.candidate.verify_distribution", verified_hosts
    )
    for now, expected in ((1000, "f" * 40), (2000, "e" * 40)):
        setup.git.remote = expected
        run_update(setup.home, stage_test_candidate, setup.git, lambda: now)
        pending = UpdateStatus.capture(setup.home)
        assert pending.pending == expected
        assert pending.active != expected
        selected = asyncio.run(open_release(setup.home, connect_release))
        assert selected.revision == expected
        assert UpdateStatus.capture(setup.home).active == expected
    run_update(setup.home, stage_test_candidate, setup.git, lambda: 3000)
    current = UpdateStatus.capture(setup.home)
    assert current.pending is None and current.outcome == "current"
    assert current.previous == "f" * 40 and current.active == "e" * 40
    assert original.active.wheel.read_bytes() == setup.wheel.read_bytes()
    assert sum("merge" in args for args in setup.git.calls) == 2


def test_plugin_updates_recheck_pause_before_applying(setup: Setup) -> None:
    state = setup.bind()
    set_paused(setup.home, True)

    with pytest.raises(Deferred, match="paused"):
        stage_test_candidate(state, setup.git.remote, setup.git)
    assert UpdateStatus.capture(setup.home).paused
    assert "merge" not in {p for args in setup.git.calls for p in args}

    def pause_before_publication(
        current: Installation, revision: str, run: Git
    ) -> None:
        current.pending = current.active.model_copy(update={"revision": revision})
        set_paused(setup.home, True)

    set_paused(setup.home, False)
    run_update(setup.home, pause_before_publication, setup.git)

    report = UpdateStatus.capture(setup.home)
    assert report.paused and report.pending is None
    assert report.outcome == "paused"


def test_plugin_updates_review_required_for_new_hook_code(setup: Setup) -> None:
    state = setup.bind()
    for host in PluginHost:
        path = setup.market / host / "plugins/cortex/dist" / setup.wheel.name
        with ZipFile(path, "a") as wheel:
            wheel.writestr("cortex/setup/plugin_start.py", b"changed startup")

    assert policy_digest(setup.market) != state.policy
    assert UpdateStatus.capture(setup.home).active is None
