"""Scripted Git and disposable installation contract for automatic updates."""

# cspell:ignore refmap noninteractive autostash

import json
import subprocess
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

import pytest

from cortex.core.runtime_state_git import git_metadata_directory
from cortex.core.workflow_entries import PACKAGE_ENV
from cortex.setup.plugin_inventory import PluginHost, file_digest
from cortex.setup.plugin_launch import read_plugin_launch
from cortex.setup.plugin_package import assemble
from cortex.setup.updates.binding import bind_installation, policy_digest
from cortex.setup.updates.checkout import advance_source
from cortex.setup.updates.scheduler import installation_lock, run_update, trigger_check
from cortex.setup.updates.source import MAIN, REMOTE, Deferred, Git, git
from cortex.setup.updates.state import Installation, set_paused
from cortex.setup.uv_launch import UvLaunchDirectories
from cortex.tools.execution.pre_commit_workspace import workspace_lease
from tests.helpers.plugin_sources import plugin_inputs


class Script:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.head = "a" * 40
        self.remote = "f" * 40
        self.origin = REMOTE
        self.branch = MAIN
        self.calls: list[tuple[str, ...]] = []

        self.pin = "d" * 40
        self.new_pin = self.pin
        self.submodule_status = ""
        self.dirty = ""
        self.base: str | None = None

    def __call__(self, root: Path, args: tuple[str, ...]) -> str:
        self.calls.append(args)
        if root != self.root:
            assert root.name == "synapse" and root.is_relative_to(self.root)
            return self.submodule_status if args[0] == "status" else self.pin
        if "merge" in args:
            self.head = args[-1]
            return ""
        if args[0] == "rev-parse" and args[1] == "--verify":
            if ":" in args[-1]:
                return self.pin if args[-1].startswith("HEAD:") else self.new_pin
            return self.head if args[-1] == "HEAD" else self.remote
        return {
            "status": self.dirty,
            "merge-base": self.base or self.head,
            "fetch": "",
            "ls-remote": f"{self.remote}\t{MAIN}",
            "remote": self.origin,
            "symbolic-ref": self.branch,
            "rev-parse": str(root),
        }[args[0]]


class Setup:
    def __init__(self, base: Path, patch: pytest.MonkeyPatch) -> None:
        self.source = base / "source"
        self.home = base / "managed plugin"
        self.market = base / "original"
        (self.source / ".git").mkdir(parents=True)
        # AI: Resolve only the scripted project's inert metadata without running Git.
        patch.setattr("cortex.core.runtime_state.git_metadata_directory", self.metadata)
        self.git = Script(self.source)
        self.synapse, self.wheel, docs = plugin_inputs(self.source, patch)
        self.dirs = UvLaunchDirectories(
            cache_dir=base / "cache", tool_dir=base / "tools"
        )
        assemble(self.synapse, self.wheel, self.market, docs, uv_directories=self.dirs)
        self.bootstrap = base / self.wheel.name
        with ZipFile(self.bootstrap, "w") as archive:
            archive.writestr("cortex/setup/updates/__main__.py", "bootstrap")

    def metadata(self, root: Path) -> Path | None:
        return root / ".git" if root == self.source else git_metadata_directory(root)

    def bind(self) -> Installation:
        return bind_installation(
            self.home, self.source, self.market, self.bootstrap, self.git
        )


@pytest.fixture
def setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Setup:
    return Setup(tmp_path.resolve(), monkeypatch)


def _write_previous_launcher(root: Path, extra: dict[str, str]) -> None:
    server, _ = read_plugin_launch(root)
    _ = server.env.pop(PACKAGE_ENV)
    server.env.update(extra)
    manifest = {"mcpServers": {"cortex": server.model_dump()}}
    _ = (root / ".mcp.json").write_text(json.dumps(manifest, indent=2) + "\n")


def test_previous_fixed_launchers(setup: Setup) -> None:
    current = policy_digest(setup.market)
    for host in PluginHost:
        _write_previous_launcher(setup.market / host / "plugins/cortex", {})
    previous = policy_digest(setup.market)

    record = setup.bind()

    assert record.policy == policy_digest(setup.market) == previous != current
    for host in PluginHost:
        root = setup.home / "marketplaces" / host / "plugins/cortex"
        server, _ = read_plugin_launch(root)
        # BELIEF: Both managed commands point at their own static package.
        assert server.env[PACKAGE_ENV] == (
            "${CLAUDE_PLUGIN_ROOT}" if host is PluginHost.CLAUDE else root.as_uri()
        )


@pytest.mark.parametrize("key", ["CUSTOM_ENV", PACKAGE_ENV])
def test_drifted_fixed_launchers(setup: Setup, key: str) -> None:
    _write_previous_launcher(setup.market / "claude/plugins/cortex", {key: "custom"})

    with pytest.raises(ValueError, match="Review custom plugin settings"):
        _ = setup.bind()
    assert not setup.home.exists()


def test_plugin_updates_preserve_both_hosts(setup: Setup) -> None:
    before = policy_digest(setup.market)
    original = file_digest(setup.wheel)
    settings = setup.source.parent / "settings.json"
    _ = settings.write_text('{"trust": false, "other": "enabled"}')

    record = setup.bind()
    set_paused(setup.home, True)
    assert (setup.home / "paused").exists()
    set_paused(setup.home, False)

    assert not (setup.home / "paused").exists()
    assert Installation.read(setup.home) == record
    assert record.active.checksum == file_digest(record.active.wheel) == original
    assert record.bootstrap != record.active.wheel
    assert record.policy == policy_digest(setup.market) == before
    assert settings.read_text() == '{"trust": false, "other": "enabled"}'
    for host in PluginHost:
        root = setup.home / "marketplaces" / host / "plugins/cortex"
        server, hook = read_plugin_launch(root)
        assert server.env.items() >= setup.dirs.environment().items()
        assert server.args[3] == record.bootstrap.as_uri()
        assert server.args[-3:] == [str(setup.home), "serve", host]
        assert hook.command.endswith(f"start {host}")
        assert record.bootstrap.as_uri() in hook.command
        assert file_digest(root / "dist" / setup.wheel.name) == original
    with pytest.raises(FileExistsError):
        _ = setup.bind()


@pytest.mark.parametrize(
    "fault", ["root", "origin", "branch", "git", "settings", "wheel", "link"]
)
def test_plugin_updates_refuse_unsafe_enrollment(setup: Setup, fault: str) -> None:
    root = setup.market / "codex/plugins/cortex"
    if fault == "root":
        setup.home = setup.source / "managed"
    elif fault == "origin":
        setup.git.origin = "https://example.com/Cortex"
    elif fault == "branch":
        setup.git.branch = "refs/heads/topic"
    elif fault == "git":
        (setup.source / ".git").rmdir()
    elif fault == "settings":
        hooks = root / "hooks/hooks.json"
        _ = hooks.write_text(hooks.read_text().replace('timeout": 15', 'timeout": 77'))
    elif fault == "wheel":
        _ = (root / "dist" / setup.wheel.name).write_bytes(b"stale")
    else:
        (root / "alias").symlink_to(setup.wheel)

    with pytest.raises((ValueError, Deferred)):
        _ = setup.bind()

    assert not setup.home.exists()


def test_plugin_updates_git_identity_and_unchanged(setup: Setup) -> None:
    state = setup.bind()
    state.active = state.active.model_copy(update={"revision": setup.git.remote})
    state.save(setup.home)
    update = Mock()

    with installation_lock(setup.home):
        run_update(setup.home, update, setup.git, lambda: 1000)
    assert not any(args[0] == "fetch" for args in setup.git.calls)
    run_update(setup.home, update, setup.git, lambda: 1000)
    run_update(setup.home, update, setup.git, lambda: 1010)

    current = Installation.read(setup.home)
    assert current.outcome == "current"
    assert current.available == setup.git.remote
    assert current.checked_out == setup.git.head
    assert current.retry_at == 1900
    assert [args for args in setup.git.calls if args[0] == "fetch"] == [
        (
            "fetch",
            "--no-tags",
            "--no-recurse-submodules",
            "--no-write-fetch-head",
            "--refmap=",
            "origin",
            MAIN,
        )
    ]
    update.assert_not_called()


def test_plugin_updates_paused_and_retry(setup: Setup) -> None:
    _ = setup.bind()
    update = Mock(side_effect=OSError("sensitive path"))
    set_paused(setup.home, True)
    run_update(setup.home, update, setup.git)
    assert not any(args[0] == "fetch" for args in setup.git.calls)
    set_paused(setup.home, False)

    now = 2000.0
    for expected in (60, 120, 240, 480, 960, 1920, 3600, 3600, 3600):
        run_update(setup.home, update, setup.git, lambda: now)
        state = Installation.read(setup.home)
        assert state.outcome == "update failed"
        assert state.retry_at == now + expected
        now = state.retry_at
    assert Installation.read(setup.home).failures == 8


@pytest.mark.parametrize("error", ["missing", "moving", "object", "network"])
def test_plugin_updates_git_failures(setup: Setup, error: str) -> None:
    _ = setup.bind()
    remote = f"{setup.git.remote}\t{MAIN}"
    script = Mock(side_effect=setup.git)

    def run(root: Path, args: tuple[str, ...]) -> str:
        if args[0] == "ls-remote":
            if error == "missing":
                return ""
            if error == "moving" and ("fetch" in [a[0] for a in setup.git.calls]):
                return "a" * 40 + "\t" + MAIN
            return remote
        if args[0] == "fetch" and error == "network":
            raise Deferred("network unavailable")
        if error == "object" and args[-1].endswith("^{commit}"):
            return "0" * 40
        return setup.git(root, args)

    run_update(setup.home, script, run)

    script.assert_not_called()
    assert Installation.read(setup.home).failures == 1


def test_plugin_updates_noninteractive_git(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GIT_DIR", "wrong")
    with patch("subprocess.check_output", return_value="ok\n") as process:
        assert git(setup.source, ("fetch",)) == "ok"
    # BELIEF: The mock captured subprocess keyword arguments.
    kwargs = process.call_args.kwargs
    assert kwargs["cwd"] == setup.source
    assert kwargs["timeout"] == 15
    assert kwargs["env"]["GIT_TERMINAL_PROMPT"] == "0"
    assert "GIT_DIR" not in kwargs["env"]
    for error in (OSError(), subprocess.TimeoutExpired("git", 15)):
        with (
            patch("subprocess.check_output", side_effect=error),
            pytest.raises(Deferred),
        ):
            _ = git(setup.source, ("fetch",))


def test_plugin_updates_detached_start(setup: Setup) -> None:
    _ = setup.bind()
    with patch("subprocess.Popen") as process:
        trigger_check(setup.home)
        assert process.call_args.kwargs["start_new_session"]
        assert process.call_args.kwargs["cwd"] == setup.home
        set_paused(setup.home, True)
        trigger_check(setup.home)
        process.assert_called_once()
    set_paused(setup.home, False)
    with patch("subprocess.Popen", side_effect=OSError()):
        trigger_check(setup.home)


@pytest.mark.parametrize(
    ("case", "reason"),
    [
        ("edit", "working tree edits"),
        ("index", "staged changes"),
        ("extra", "untracked files"),
        ("submodule", "unsafe Synapse"),
        ("changed-pin", "pin changed"),
        ("ahead", "local commits ahead"),
        ("diverged", "diverged main"),
        ("busy", "checkout busy"),
        ("worker", "checkout occupied"),
        ("intervening", "working tree edits"),
        ("moved", "main moved"),
        ("head", "local HEAD changed"),
        ("task", "active Cortex task"),
        ("remote", "unexpected origin"),
        ("branch", "expected branch main"),
    ],
)
def test_plugin_updates_protect_checkout(setup: Setup, case: str, reason: str) -> None:
    initial = setup.bind()
    original = setup.git.head
    setup.git.dirty = {"edit": " M file", "index": "M  file", "extra": "?? new"}.get(
        case, ""
    )
    configure_checkout(setup, case)

    with ExitStack() as stack:
        if case == "worker":
            _ = stack.enter_context(workspace_lease(setup.source, "b" * 12))
        if case == "task":
            _ = stack.enter_context(
                patch(
                    "cortex.setup.updates.checkout.load_locks_registry",
                    return_value={
                        "active": Mock(expires_at="2099-05-01T00:00:00+00:00")
                    },
                )
            )
        run_update(setup.home, advance_source, concurrent_edit(setup, case))

    result = Installation.read(setup.home)
    assert reason in result.outcome
    assert result.active == initial.active
    assert not any("merge" in args for args in setup.git.calls)
    assert setup.git.head == ("b" * 40 if case == "head" else original)


def concurrent_edit(setup: Setup, case: str) -> Git:
    def run(root: Path, args: tuple[str, ...]) -> str:
        result = setup.git(root, args)
        if args[0] == "merge-base":
            if case == "intervening":
                setup.git.dirty = " M changed"
            if case == "moved":
                setup.git.remote = "b" * 40
            if case == "head":
                setup.git.head = "b" * 40
        return result

    return run


def configure_checkout(setup: Setup, case: str) -> None:
    if case == "busy":
        (setup.source / ".git/index.lock").touch()
    elif case == "remote":
        setup.git.origin = "file:///wrong"
    elif case == "branch":
        setup.git.branch = "refs/heads/feature"
    elif case == "ahead":
        setup.git.base = setup.git.remote
    elif case == "diverged":
        setup.git.base = "0" * 40
    elif case == "submodule":
        setup.git.submodule_status = "?? local"
    elif case == "changed-pin":
        setup.git.new_pin = "c" * 40


def test_plugin_updates_advance_once(setup: Setup) -> None:
    state = setup.bind()
    with pytest.raises(Deferred, match="unknown checkout"):
        advance_source(state, setup.git.remote, setup.git)

    run_update(setup.home, advance_source, setup.git, lambda: 1000)
    run_update(setup.home, advance_source, setup.git, lambda: 2000)

    assert Installation.read(setup.home).checked_out == setup.git.remote
    assert [args for args in setup.git.calls if "merge" in args] == [
        (
            "-c",
            "submodule.recurse=false",
            "merge",
            "--ff-only",
            "--no-autostash",
            "--no-overwrite-ignore",
            "--no-edit",
            setup.git.remote,
        )
    ]
    assert setup.git.head == setup.git.remote
