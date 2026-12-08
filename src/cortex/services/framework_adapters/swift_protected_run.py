# cspell:words securityd secd cloudkeychainproxy pypirc iokit
"""Protect project data and credentials in native SwiftPM test processes."""

import json
import os
import shutil
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile, mkdtemp

from cortex.config.swift_parallel_config import SwiftProtectedRunConfig

from .swift_test_process import run_timed_swift_test

_SANDBOX = "/usr/bin/sandbox-exec"
_PATH = "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:/opt/homebrew/sbin"
_KEYCHAIN_SERVICES = (
    "com.apple.securityd",
    "com.apple.securityd.xpc",
    "com.apple.secd",
    "com.apple.security.keychain",
    "com.apple.security.cloudkeychainproxy3",
)
_RUNTIME_KEYS = (
    "DEVELOPER_DIR",
    "LANG",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "RUN_MLX_TESTS",
    "SWIFT_TEST_ALLOW_METAL",
)
_PROTECTED_CHILDREN = (
    ".aws",
    ".config",
    ".gnupg",
    ".kube",
    ".netrc",
    ".ssh",
    ".git-credentials",
    ".npmrc",
    ".pypirc",
    "Library/Keychains",
)
_ENV_OVERRIDES = frozenset(
    (
        "TMPDIR",
        "TMP",
        "TEMP",
        "LLVM_PROFILE_FILE",
        "CORTEX_SWIFT_TEST_WORKER_ROOT",
        "MLX_DISABLE_METAL",
    )
)


def _seatbelt_paths(paths: tuple[Path, ...]) -> str:
    # AI: Include lexical and effective paths so a configured symlink cannot escape the restriction.
    resolved = sorted({path for item in paths for path in (item, item.resolve())})
    return " ".join(f"(subpath {json.dumps(str(path))})" for path in resolved)


def _project_paths(root: Path, paths: tuple[str, ...]) -> tuple[Path, ...]:
    result: list[Path] = []
    for name in paths:
        candidate = Path(name)
        path = Path(os.path.abspath(root / candidate))
        if (
            candidate.is_absolute()
            or not path.is_relative_to(root.parent)
            or root.is_relative_to(path)
            or root.is_relative_to(path.resolve())
        ):
            raise ValueError("Swift protected paths must name project or sibling data")
        result.append(path)
    return tuple(result)


def _run_rules(
    root: Path, state: Path, blocked: tuple[Path, ...], read_only: tuple[Path, ...]
) -> str:
    home = Path.home()
    credentials = tuple(home / name for name in _PROTECTED_CHILDREN)
    blocked = (*blocked, *credentials, Path("/Library/Keychains"))
    readonly = (
        *read_only,
        root / ".git",
        root / "Sources",
        root / "Tests",
        state / "settings.json",
        state / "policies",
        state / "tools",
    )
    services = " ".join(
        f"(global-name {json.dumps(name)})" for name in _KEYCHAIN_SERVICES
    )
    return (
        f"(deny file-read* file-write* {_seatbelt_paths(blocked)})\n"
        f"(deny file-write* {_seatbelt_paths(readonly)})\n"
        f"(deny mach-lookup {services})\n"
    )


@dataclass(frozen=True)
class SwiftProtectedRun:
    """One disposable test environment with kernel-enforced filesystem protection."""

    root: Path
    state: Path
    configuration: SwiftProtectedRunConfig
    rules: str
    child_path: str
    inherited: Mapping[str, str]

    @classmethod
    def prepare(
        cls, root: Path, config: SwiftProtectedRunConfig
    ) -> "SwiftProtectedRun":
        """Create private data and settings and prepare a shared Seatbelt policy."""
        blocked = _project_paths(root, config.blocked_paths)
        read_only = _project_paths(root, config.read_only_paths)
        state = Path(mkdtemp(prefix="cortex-swift-protected-")).resolve()
        for name in ("data", "home", "tmp", "policies"):
            (state / name).mkdir(mode=0o700)
        path = _PATH
        if config.python is not None:
            python = shutil.which(config.python, path=_PATH)
            if python is None:
                raise ValueError(
                    f"Required Swift test interpreter missing: {config.python}"
                )
            tools = state / "tools"
            tools.mkdir(mode=0o700)
            (tools / "python3").symlink_to(Path(python).resolve(strict=True))
            path = f"{tools}:{path}"
        rules = _run_rules(root, state, blocked, read_only)
        settings = state / "settings.json"
        descriptor = os.open(settings, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump({config.data_environment: str(state / "data")}, stream)
        inherited = {key: os.environ[key] for key in _RUNTIME_KEYS if key in os.environ}
        return cls(root, state, config, rules, path, inherited)

    def environment(self, overrides: Mapping[str, str]) -> dict[str, str]:
        """Start from a small allowlist and use disposable paths for every test."""
        if not overrides.keys() <= _ENV_OVERRIDES:
            raise ValueError(
                "Unexpected environment overrides for the Swift test process"
            )
        # AI: TradeWing's optional live broker calls use the usual CI no-token branch.
        temporary = str(self.state / "tmp")
        env = {
            **self.inherited,
            "CI": "1",
            "HOME": str(self.state / "home"),
            "PATH": self.child_path,
            "TMPDIR": temporary,
            "TMP": temporary,
            "TEMP": temporary,
            self.configuration.data_environment: str(self.state / "data"),
            self.configuration.settings_environment: str(self.state / "settings.json"),
            **overrides,
        }
        if worker := overrides.get("CORTEX_SWIFT_TEST_WORKER_ROOT"):
            data = Path(worker) / "data"
            data.mkdir(mode=0o700, exist_ok=True)
            env[self.configuration.data_environment] = str(data)
        return env

    def _command(self, argv: list[str]) -> list[str]:
        if argv[0] == _SANDBOX:
            # AI: The CPU policy remains the outer limit. Seatbelt cannot be nested.
            if argv[1] != "-f":
                raise ValueError("Unsupported Swift worker sandbox command")
            base = Path(argv[2]).read_text(encoding="utf-8")
            if "(deny network*)" not in base or "(deny iokit-open)" not in base:
                raise ValueError("Swift worker lost its resource restrictions")
            tail = argv[3:]
        else:
            base = "(version 1)\n(allow default)\n"
            tail = argv
        with NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.state / "policies", delete=False
        ) as policy:
            _ = policy.write(base + self.rules)
        return [_SANDBOX, "-f", policy.name, *tail]

    def native(
        self, root: Path, argv: list[str], timeout: int, env: dict[str, str]
    ) -> subprocess.CompletedProcess[bytes]:
        """Run inventories and test bodies within the protected environment."""
        if root != self.root:
            raise ValueError("Swift protected run was created for a different checkout")
        return run_timed_swift_test(
            self._command(argv), root, timeout, self.environment(env)
        )

    def swift(
        self, args: list[str], timeout: int, env: dict[str, str]
    ) -> subprocess.CompletedProcess[str]:
        """Use the existing package cache and guard SwiftPM's executable discovery."""
        command = [
            "/usr/bin/swift",
            args[0],
            "--disable-automatic-resolution",
            *args[1:],
        ]
        if args[0] == "test" and args[-1] == "list":
            # AI: SwiftPM starts bundle hosts during discovery. The outer profile also
            # covers the manifest subprocess when SwiftPM's inner sandbox is unavailable.
            command.insert(2, "--disable-sandbox")
            raw = self.native(self.root, command, timeout, env)
        elif args[0] == "build":
            raw = run_timed_swift_test(
                command, self.root, timeout, self.environment(env)
            )
        else:
            raise ValueError("Unexpected SwiftPM command in a protected run")
        return subprocess.CompletedProcess(
            args,
            raw.returncode,
            raw.stdout.decode("utf-8", errors="replace"),
            raw.stderr.decode("utf-8", errors="replace"),
        )
