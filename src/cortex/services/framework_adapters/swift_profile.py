"""Run LLVM coverage tools and merge fresh SwiftPM profiles."""

import subprocess
from collections.abc import Sequence
from pathlib import Path


def swift_llvm_command(args: list[str], timeout: int) -> bytes:
    """Run the active Xcode toolchain and reject incomplete coverage exports."""
    result = subprocess.run(["xcrun", *args], capture_output=True, timeout=timeout)
    if result.returncode or result.stderr:
        details = result.stderr.decode("utf-8", errors="replace").strip()[-2000:]
        raise ValueError(f"{args[0]} produced unreliable coverage. {details}")
    return result.stdout


def merge_swift_profiles(profiles: Sequence[Path], output: Path, timeout: int) -> None:
    """Merge independent LLVM profiles without tolerating input warnings."""
    if not profiles or len({path.resolve() for path in profiles}) != len(profiles):
        raise ValueError("LLVM profiles must be present and distinct")
    if not all(
        path.is_file() and not path.is_symlink() and path.stat().st_size
        for path in profiles
    ):
        raise ValueError("LLVM requires a fresh nonempty profile from every worker")
    merge = ["llvm-profdata", "merge", "-sparse", *map(str, profiles)]
    _ = swift_llvm_command([*merge, "-o", str(output)], timeout)
