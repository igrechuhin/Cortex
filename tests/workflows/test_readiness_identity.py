"""Identity comparisons over synthetic metadata only, with no repository checkout."""

# cspell:ignore DIRC gitdir
import hashlib
from pathlib import Path

import pytest

import cortex
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.discovery.published_inventory import published_tool_names
from cortex.tools.session.readiness import Readiness, Severity
from cortex.tools.session.readiness_capabilities import Capabilities
from cortex.tools.session.readiness_identity import identities

_REV = "abcde" * 8
_OTHER = "0" * 40


async def test_same_version_and_tool_inventory_can_hide_operation_drift() -> None:
    current = await Capabilities.inspect()
    # AI: In-process tests can hide protected tools outside an agent session.
    current.tools = set(published_tool_names())
    earlier = current.model_copy(deep=True)
    earlier.handoff.difference_update(
        {"diagnose", "contract", "timeline", "preview", "inspect", "rerun"}
    )

    observed = [Readiness(findings=c.findings()) for c in (current, earlier)]

    assert current.tools == earlier.tools
    assert {"diagnose", "contract"} <= current.handoff
    assert observed[0].status is Severity.CONFIRMED
    assert observed[1].status is Severity.BLOCKED
    assert "missing contract" in observed[1].text


def _index(root: Path, mode: int = 0o160000, flags: int = 0) -> Path:
    target = get_cortex_path(root, CortexResourceType.SYNAPSE)
    name = target.relative_to(root).as_posix().encode()
    header = b"DIRC" + (2).to_bytes(4) + (2).to_bytes(4)
    first = bytes(62) + b"dummy" + bytes(5)
    fixed = bytes(24) + mode.to_bytes(4) + bytes(12)
    second = fixed + bytes.fromhex(_REV) + flags.to_bytes(2) + name
    raw = header + first + second + bytes(8 - len(second) % 8)
    path = root / ".git" / "index"
    path.parent.mkdir(exist_ok=True)
    _ = path.write_bytes(raw + hashlib.sha1(raw, usedforsecurity=False).digest())
    return path


def _head(root: Path, revision: str = _REV) -> Path:
    path = get_cortex_path(root, CortexResourceType.SYNAPSE) / ".git"
    path.mkdir(parents=True)
    _ = (path / "HEAD").write_text(revision)
    return path


def test_unknown_metadata_stays_unknown(tmp_path: Path) -> None:
    result = Readiness(findings=identities(tmp_path))
    assert result.status is Severity.UNKNOWN
    assert result.findings[0].observed == cortex.__version__
    assert all(item.expected is None for item in result.findings)
    assert "unknown" in result.text


def test_staged_revision_and_project_match(tmp_path: Path) -> None:
    project = f'[project]\nname="cortex"\nversion="{cortex.__version__}"'
    _ = (tmp_path / "pyproject.toml").write_text(project)
    _ = _index(tmp_path)
    git = _head(tmp_path, "ref: refs/heads/main")
    (git / "refs/heads").mkdir(parents=True)
    _ = (git / "refs/heads/main").write_text(_REV)
    result = Readiness(findings=identities(tmp_path))

    assert result.status is Severity.CONFIRMED
    assert result.findings[1].observed == _REV
    assert "No checks ran" in result.text


def test_submodule_pointer_packed_revision_and_drift(tmp_path: Path) -> None:
    _ = _index(tmp_path)
    path = get_cortex_path(tmp_path, CortexResourceType.SYNAPSE)
    path.mkdir(parents=True)
    git = tmp_path / ".git/modules/example"
    git.mkdir(parents=True)
    _ = (path / ".git").write_text(f"gitdir: {git}")
    _ = (git / "HEAD").write_text("ref: refs/heads/main")
    _ = (git / "packed-refs").write_text(f"{_OTHER} refs/heads/main\n")
    _ = (tmp_path / "pyproject.toml").write_text(
        '[project]\ndependencies = ["cortex == 99.0.1"]'
    )
    report = Readiness(findings=identities(tmp_path))

    assert report.status is Severity.WARNING
    assert all(
        f.remediation and f.severity is Severity.WARNING for f in report.findings
    )
    assert _OTHER in report.text and _REV in report.text
    assert "99.0.1" in report.text


@pytest.mark.parametrize("content", ["gitdir: ../../outside", "not a pointer"])
def test_untrusted_pointer_and_metadata(tmp_path: Path, content: str) -> None:
    path = get_cortex_path(tmp_path, CortexResourceType.SYNAPSE)
    path.mkdir(parents=True)
    _ = (path / ".git").write_text(content)
    _ = (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="cortex"\nversion="private-sentinel"'
    )
    result = Readiness(findings=identities(tmp_path))
    assert result.status is Severity.UNKNOWN
    assert "private-sentinel" not in result.model_dump_json()
    assert result.findings[1].observed is None


@pytest.mark.parametrize("head", ["ref: refs/heads/../HEAD", "bad", _REV])
def test_incomplete_and_untrusted_evidence(tmp_path: Path, head: str) -> None:
    _ = _head(tmp_path, head)
    config = tmp_path / "pyproject.toml"
    _ = config.write_bytes(bytes(262145))
    path = _index(tmp_path, flags=0x1000)
    assert identities(tmp_path)[1].expected is None
    _ = path.write_bytes(b"DIRC" + (2).to_bytes(4) + bytes(40))
    assert identities(tmp_path)[1].expected is None
    _ = path.write_bytes(b"invalid")
    assert identities(tmp_path)[1].expected is None
    assert identities(tmp_path)[0].expected is None
