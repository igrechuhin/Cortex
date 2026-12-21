"""Public plan baseline recovery on isolated files and pinned Git observations."""

import hashlib
import json
import subprocess
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock, patch

import pytest

from cortex.core.plan_acceptance import acceptance_error
from cortex.tools.plans.plan import plan

_MODULE = "cortex.tools.plans.baseline_repair"
_COMMIT = "c" * 40
_PLAN = (
    b"---\nstatus: PENDING\nacceptance: 1\n---\n\n## Success Criteria\n\n"
    b"- [required] sample | Preserve inputs | Check digests | PASS\n"
)


def _path(root: Path, body: bytes) -> Path:
    target = root / ".cortex" / "plans" / "example.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    _ = target.write_bytes(body)
    return target


async def _request(
    root: Path, body: bytes, *, slug: str = "example", **options: object
) -> dict[str, object]:
    payload = {
        "expected_sha256": hashlib.sha256(body).hexdigest(),
        "original_commit": _COMMIT,
        "reason": "Verify unchanged original",
        "dry_run": False,
        **options,
    }
    with (
        patch(
            f"{_MODULE}.get_or_resolve_project_root",
            new_callable=AsyncMock,
            return_value=str(root),
        ),
        patch("cortex.core.mcp_stability_usage.get_current_managers", return_value={}),
    ):
        raw = await plan(
            operation="repair_acceptance_baseline",
            slug=slug,
            content=json.dumps(payload),
        )
    return cast(dict[str, object], json.loads(raw))


def _git_reads(root: Path, body: bytes) -> list[bytes]:
    return [bytes(root) + b"\nfalse\n", _COMMIT.encode() + b"\n", body, body, body]


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [_PLAN, _PLAN.replace(b"\n", b"\r\n")])
async def test_only_adds_missing_seal_and_still_requires_results(
    tmp_path: Path, body: bytes
) -> None:
    target = _path(tmp_path, body)
    with patch(f"{_MODULE}._git", side_effect=_git_reads(tmp_path, body) * 2):
        preview = await _request(tmp_path, body, dry_run=True)
        assert preview["mutation_performed"] is False
        assert target.read_bytes() == body
        applied = await _request(tmp_path, body)
    assert applied["mutation_performed"] is True, applied
    after = target.read_bytes()
    assert preview["after_sha256"] == hashlib.sha256(after).hexdigest()
    assert not acceptance_error(after.decode())
    assert acceptance_error(after.decode(), complete=True)
    lines = after.splitlines(keepends=True)
    assert lines.pop(3).startswith(b"acceptance_baseline: ")
    assert b"".join(lines) == body
    retry = await _request(tmp_path, after)
    assert retry["status"] == "error"
    assert target.read_bytes() == after


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body",
    [
        _PLAN.replace(b"acceptance: 1\n", b""),
        _PLAN.replace(b"PENDING", b"DONE"),
        _PLAN.replace(b"PENDING", b"CANCELLED"),
        _PLAN.replace(b"PENDING", b"PENDING\nstatus: READY"),
        _PLAN.replace(b"acceptance: 1", b"acceptance: 1\nacceptance: 1"),
        _PLAN.replace(b"acceptance: 1", b"acceptance: 1\nacceptance_baseline: pending"),
        _PLAN.replace(b"acceptance: 1", b"acceptance: 1\nacceptance_baseline: wrong"),
        _PLAN.replace(b"acceptance: 1", b'acceptance: 1\n"acceptance_baseline": abc'),
        _PLAN.replace(b"PASS", b"PASS | pass | ok | [proof](proof.md)"),
        _PLAN.replace(b"required", b"recommended"),
    ],
)
async def test_unsafe_definitions_never_resealed(tmp_path: Path, body: bytes) -> None:
    target = _path(tmp_path, body)
    with patch(f"{_MODULE}._git") as read_git:
        result = await _request(tmp_path, body)
    read_git.assert_not_called()
    assert result["status"] == "error"
    assert result["mutation_performed"] is False
    assert target.read_bytes() == body


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "options",
    [
        {"dry_run": "false"},
        {"original_commit": "HEAD"},
        {"expected_sha256": "0" * 64},
        {"reason": "  "},
        {"slug": "../example"},
        {"unexpected": "extra"},
    ],
)
async def test_invalid_request(tmp_path: Path, options: dict[str, str]) -> None:
    target = _path(tmp_path, _PLAN)
    result = await _request(tmp_path, _PLAN, **options)
    assert result["status"] == "error"
    assert result["mutation_performed"] is False
    assert target.read_bytes() == _PLAN


@pytest.mark.asyncio
@pytest.mark.parametrize("index", range(5))
async def test_git_uncertainty_preserves_original(tmp_path: Path, index: int) -> None:
    target = _path(tmp_path, _PLAN)
    reads = _git_reads(tmp_path, _PLAN)
    reads[index] += b"another version\n"
    with patch(f"{_MODULE}._git", side_effect=reads):
        result = await _request(tmp_path, _PLAN)
    assert result["status"] == "error"
    assert result["mutation_performed"] is False
    assert target.read_bytes() == _PLAN


@pytest.mark.asyncio
@pytest.mark.parametrize("code", [0, 1])
async def test_git_read_failure(tmp_path: Path, code: int) -> None:
    target = _path(tmp_path, _PLAN)
    outcome = subprocess.CompletedProcess(["git"], code, stdout=b"")
    with patch(f"{_MODULE}.subprocess.run", return_value=outcome):
        result = await _request(tmp_path, _PLAN)
    assert result["mutation_performed"] is False
    assert result["status"] == "error"
    assert target.read_bytes() == _PLAN
