# cspell:words reflog getuid
"""Evidence for retrying the final Git and reporting steps of one ordered commit."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from cortex.core.path_resolver import (
    CortexResourceType,
    augmented_environ_with_project_venv_bins,
    get_cortex_path,
)
from cortex.core.quality_gate_config import SwiftTestOutput
from cortex.tools.execution.pre_commit_documentation import DocumentationCommitVerdict
from cortex.tools.execution.pre_commit_final_tree import (
    FinalSwiftResult,
    StagedCandidate,
)
from cortex.tools.execution.pre_commit_workspace import (
    LEASE_FD_ENV,
    LEASE_OWNER_ENV,
    LEASE_REQUEST_ENV,
)
from cortex.tools.execution.swift_commit_tests import SwiftSelectionVerdict

_MAX_RECEIPT_AGE = 900
_MAX_INPUTS = 250_000
_TOOLS = (
    "git",
    "python",
    "python3",
    "uv",
    "pytest",
    "ruff",
    "black",
    "pyright",
    "node",
    "npm",
    "cspell",
    "rumdl",
    "swift",
    "swiftformat",
    "swiftlint",
    "xcrun",
    "xcodebuild",
    "clang",
    "make",
)
_GENERATED_NAMES = {
    ".git",
    ".DS_Store",
    "__pycache__",
    ".pytest_cache",
    ".ruff_cache",
}
_COORDINATION_ENV = {
    LEASE_FD_ENV,
    LEASE_OWNER_ENV,
    LEASE_REQUEST_ENV,
    "CORTEX_SESSION_ID",
}
_COMPILER_CACHE_NAMES = {
    "CompilationCache.noindex",
    "Index.noindex",
    "Intermediates.noindex",
    "ModuleCache.noindex",
    "SDKStatCaches.noindex",
}


class CommitInputs(BaseModel):
    """Stable check inputs and build products left by the verified run."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    sources: str = Field(pattern=r"^[0-9a-f]{64}$")
    products: str | None = Field(pattern=r"^[0-9a-f]{64}$")


ORDERED_COMMIT_RECEIPT_VERSION = 2


class OrderedCommitReceipt(BaseModel):
    """Worker-written proof scoped to one authorized commit request."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    version: int = Field(ge=1, le=ORDERED_COMMIT_RECEIPT_VERSION)
    run_id: str = Field(pattern=r"^[0-9a-f]{12}$")
    candidate: StagedCandidate
    message_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    verified_at: float = Field(gt=0, allow_inf_nan=False)
    inputs: CommitInputs | None
    verdict: FinalSwiftResult | SwiftSelectionVerdict | DocumentationCommitVerdict
    transaction: str = Field(pattern=r"^[0-9a-f]{32}$")
    commit_sha: str | None = Field(default=None, pattern=r"^[0-9a-f]{40,64}$")
    reused_verification: bool = False

    def matches(self, run_id: str, message: str, tree: str | None) -> bool:
        """Match the original authorization and the complete green verdict."""
        return (
            self.run_id == run_id
            and self.candidate.tree == tree
            and self.message_hash == hash_message(message)
            and self.verdict.passed()
        )

    def permits_retry(
        self, candidate: StagedCandidate, inputs: CommitInputs | None
    ) -> bool:
        """Require fresh evidence and a second observation of the same inputs."""
        return (
            # AI: Version one can recover a completed Git result, but cannot
            # authorize a retry because it predates staged Markdown validation.
            self.version == ORDERED_COMMIT_RECEIPT_VERSION
            and candidate == self.candidate
            and self.commit_sha is None
            and inputs is not None
            and inputs.products is not None
            and inputs == self.inputs
            and 0 <= time.time() - self.verified_at <= _MAX_RECEIPT_AGE
        )

    @property
    def reflog_action(self) -> str:
        """Tag the ordinary Git transaction so reporting can survive worker exit."""
        return f"cortex-ordered-commit-{self.transaction}"


def hash_message(message: str) -> str:
    """Bind the authorized message without duplicating it in the receipt."""
    return hashlib.sha256(message.encode()).hexdigest()


def receipt_path(result_path: Path) -> Path:
    """Keep proof independent of the replaceable polling envelope."""
    return result_path.with_suffix(".verified.json")


def read_receipt(result_path: Path) -> OrderedCommitReceipt | None:
    """Accept only private, regular worker files and the known schema."""
    try:
        fd = os.open(
            receipt_path(result_path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        )
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or info.st_size > 8192
            ):
                return None
            return OrderedCommitReceipt.model_validate_json(
                stream.read(8193), strict=True
            )
    except (OSError, ValidationError):
        return None


def write_receipt(result_path: Path, receipt: OrderedCommitReceipt) -> None:
    """Publish complete evidence before Git may move the branch."""
    path = receipt_path(result_path)
    fd, name = tempfile.mkstemp(prefix=".ordered-commit-", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            _ = stream.write(receipt.model_dump_json())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(name).unlink(missing_ok=True)


def _git(root: Path, *args: str) -> bytes:
    return subprocess.check_output(
        ["git", "--no-optional-locks", *args],
        cwd=root,
        timeout=10,
        stderr=subprocess.DEVNULL,
    )


def committed_revision(root: Path, receipt: OrderedCommitReceipt) -> str | None:
    """Recover reporting only for the worker's exact completed transaction."""
    candidate = receipt.candidate
    if candidate.root != str(root.resolve()) or candidate.branch is None:
        return None
    try:
        revision = receipt.commit_sha or _reflog_revision(
            root, candidate.branch, receipt
        )
        if revision is None:
            return None
        identity = (
            _git(root, "show", "-s", "--format=%H %T %P", revision, "--")
            .decode()
            .split()
        )
        if identity[:3] == [revision, candidate.tree, candidate.head]:
            return revision
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return None


def _reflog_revision(
    root: Path, branch: str, receipt: OrderedCommitReceipt
) -> str | None:
    """Find the exact update if Git moved HEAD before the worker recorded its SHA."""
    entry = _git(root, "reflog", "show", "-1", "--format=%H%x00%gs", branch)
    revision, _, action = entry.partition(b"\0")
    if action.startswith(receipt.reflog_action.encode() + b": "):
        return revision.decode()
    return None


def _file_stamp(path: Path, local_root: Path) -> tuple[int, ...]:
    info = path.lstat()
    target = path.resolve(strict=True) if stat.S_ISLNK(info.st_mode) else path
    if target != path:
        linked = target.stat()
        if stat.S_ISDIR(linked.st_mode) and target.is_relative_to(local_root):
            # AI: The checkout walk observes the files under this internal target.
            return (info.st_mode, info.st_ino, info.st_ctime_ns)
        if not stat.S_ISREG(linked.st_mode):
            raise ValueError("The ordered commit has an unproven input symlink")
        return (*_stamp(info), *_stamp(linked))
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("The ordered commit has an unsupported input")
    return _stamp(info)


def _stamp(info: os.stat_result) -> tuple[int, ...]:
    # AI: Include change time and inode so retaining mtime or replacing a file
    # cannot make an edited local input look unchanged.
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _raise_walk_error(error: OSError) -> None:
    raise error


def _walk_inputs(
    root: Path, outputs: set[Path], local_root: Path, project_root: Path
) -> Iterator[tuple[str, tuple[int, ...]]]:
    for current, directories, files in os.walk(root, onerror=_raise_walk_error):
        directory = Path(current)
        for name in sorted(set(directories) | set(files)):
            path = directory / name
            if _ignored_input(path, project_root, outputs):
                if name in directories:
                    directories.remove(name)
                continue
            if name in directories and not path.is_symlink():
                yield str(path), (path.stat().st_mode,)
            else:
                if name in directories:
                    directories.remove(name)
                yield str(path), _file_stamp(path, local_root)
        directories.sort()


def _ignored_input(path: Path, root: Path, outputs: set[Path]) -> bool:
    if path.name in _GENERATED_NAMES or path in outputs:
        return True
    if path.is_relative_to(root / ".build"):
        return path.name in _COMPILER_CACHE_NAMES or (
            path.name == "index" and path.parent.name in {"debug", "release"}
        )
    if path.name.startswith(".wal_"):
        return path.parent == (root / SwiftTestOutput.TOOL_WAL).parent
    return False


def _generated_outputs(root: Path) -> set[Path]:
    memory = get_cortex_path(root, CortexResourceType.MEMORY_BANK)
    local_cortex = memory.parent
    # AI: Keep SwiftPM dependency inputs and other unknown ignored files in scope.
    return {
        get_cortex_path(root, CortexResourceType.CACHE),
        get_cortex_path(root, CortexResourceType.SESSION),
        local_cortex / "experience" / "experience.db",
        local_cortex / "experience" / "experience.db-wal",
        local_cortex / "experience" / "experience.db-shm",
        local_cortex / "temporal.db",
        local_cortex / "temporal.db-wal",
        local_cortex / "temporal.db-shm",
        memory / "log.md",
        # AI: Polling the MCP job itself appends to this passive tool telemetry.
        root / SwiftTestOutput.TOOL_WAL,
        root / ".coverage",
        root / ".mypy_cache",
    }


def _build_products(root: Path) -> set[Path]:
    if not (root / "Package.swift").is_file():
        return set()
    return {
        root / ".build" / name
        for name in (
            "arm64-apple-macosx",
            "debug",
            "release",
            "debug.yaml",
            "release.yaml",
            "build.db",
            ".lock",
            "out",
            "manifest.db",
            "manifest.db-wal",
            "manifest.db-shm",
            "manifest.pif",
            "plugin-tools.yaml",
            ".buildSystem_debug",
            ".buildSystem_release",
        )
    }


def _runtime_inputs(root: Path) -> bytes:
    env = augmented_environ_with_project_venv_bins(root)
    tools = {name: shutil.which(name, path=env.get("PATH")) for name in _TOOLS}
    versions = {
        name: (path, _file_stamp(Path(path).absolute(), root))
        for name, path in tools.items()
        if path is not None
    }
    return json.dumps(
        [
            platform.uname(),
            sys.version,
            sys.executable,
            _file_stamp(Path(sys.executable), root),
            {key: value for key, value in env.items() if key not in _COORDINATION_ENV},
            versions,
            _swift_toolchain(root),
        ],
        sort_keys=True,
    ).encode()


def _swift_toolchain(root: Path) -> tuple[tuple[str, tuple[int, ...]], ...]:
    if sys.platform != "darwin" or not (root / "Package.swift").is_file():
        return ()
    values: list[tuple[str, tuple[int, ...]]] = []
    for args, suffix in (
        (("--find", "swiftc"), ""),
        (("--show-sdk-path",), "SDKSettings.json"),
    ):
        selected = subprocess.check_output(
            ["/usr/bin/xcrun", *args], cwd=root, stderr=subprocess.DEVNULL, timeout=10
        )
        path = Path(os.fsdecode(selected.strip())) / suffix
        values.append((str(path), _file_stamp(path, root)))
    return tuple(values)


def _runtime_roots(root: Path) -> tuple[Path, ...]:
    runtime = Path(__file__).resolve().parents[2]
    venv = Path(sys.prefix).resolve()
    paths = (root, runtime, venv) if sys.prefix != sys.base_prefix else (root, runtime)
    return tuple(
        path
        for index, path in enumerate(paths)
        if not any(path.is_relative_to(parent) for parent in paths[:index])
    )


def observe_commit_inputs(
    root: Path,
    timeout: int,
    coverage: float,
    run_id: str | None,
    *,
    include_products: bool = False,
) -> CommitInputs | None:
    """Identify local checker inputs, or decline reuse when they are unprovable."""
    root = root.resolve()
    try:
        digest = hashlib.sha256(_runtime_inputs(root))
        digest.update(_git(root, "config", "--null", "--list", "--show-origin"))
        digest.update(json.dumps([timeout, coverage]).encode())
        if run_id is not None:
            state = get_cortex_path(root, CortexResourceType.SESSION)
            digest.update((state / run_id / "commit" / "pipeline.json").read_bytes())
        products = _build_products(root)
        outputs = _generated_outputs(root) | products
        for tree in _runtime_roots(root):
            for entry in _input_records(tree, outputs, tree, root):
                digest.update(entry)
        return CommitInputs(
            sources=digest.hexdigest(),
            products=_hash_products(root, products) if include_products else None,
        )
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError):
        return None


def _input_records(
    root: Path, outputs: set[Path], local_root: Path, project_root: Path
) -> Iterator[bytes]:
    for index, entry in enumerate(
        _walk_inputs(root, outputs, local_root, project_root)
    ):
        if index >= _MAX_INPUTS:
            raise ValueError("The ordered commit input footprint exceeded its limit")
        yield json.dumps(entry, ensure_ascii=True).encode() + b"\n"


def _hash_products(root: Path, products: set[Path]) -> str:
    # AI: The build can write these paths during the checks. Bind what the
    # completed checks left so a retry can detect a subsequently replaced binary.
    digest = hashlib.sha256()
    for path in sorted(products):
        if path.is_dir() and not path.is_symlink():
            for entry in _input_records(path, set(), root, root):
                digest.update(entry)
        elif path.exists() or path.is_symlink():
            digest.update(json.dumps((str(path), _file_stamp(path, root))).encode())
    return digest.hexdigest()
