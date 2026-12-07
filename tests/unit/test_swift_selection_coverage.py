"""Keep invalid LLVM counts out of selected SwiftPM coverage."""

import subprocess
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from cortex.services.framework_adapters.swift_test_instrumented import (
    swift_coverage_views,
)


@pytest.mark.parametrize(
    ("raw_count", "read_view"),
    [("0", True), ("938", True), ("18446744073709551614", False)],
)
def test_selected_coverage_checks_raw_counters(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    raw_count: str,
    read_view: bool,
) -> None:
    root = tmp_path.resolve()
    source = "Sources/Core.swift"
    exported = f"SF:{root / source}\nDA:1,{raw_count}\nend_of_record\n".encode()
    run = MagicMock(
        side_effect=[
            subprocess.CompletedProcess([], 0, exported, b""),
            subprocess.CompletedProcess([], 0, b"1|1|let value = 42\n", b""),
        ]
    )
    monkeypatch.setattr(subprocess, "run", run)

    result = swift_coverage_views(
        root, root / "fresh.profdata", [root / "CoreTests"], (source,), 2
    )

    assert (result is not None) is read_view
    assert run.call_count == (2 if read_view else 1)
    assert "--format=lcov" in run.call_args_list[0].args[0]
