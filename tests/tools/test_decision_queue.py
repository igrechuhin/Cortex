"""The queue authorizes before lookup and exposes only bounded public fields."""

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from unittest.mock import AsyncMock

import pytest
from fastmcp.server.auth.auth import AccessToken
from pydantic import BaseModel

from cortex.core.runtime_state_git import project_state_key
from cortex.experience import decision_authority
from cortex.experience.decision_evidence import (
    DecisionRequest,
    DecisionSubject,
    ReviewInputs,
)
from cortex.experience.decision_store import decision_transaction, save_decision
from cortex.tools.session import decision_queue as queue
from cortex.tools.session import queue_sources, workflow_preview
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from tests.tools.pipeline_handoff_test_support import (
    patch_pipeline_handoff_project_root,
)


class _Registry(BaseModel):
    root: Path
    grants: list[dict[str, object]]
    token: AccessToken

    def read(self, path: Path) -> bytes:
        assert str(path) == "/etc/cortex-decision-queue.json"
        return json.dumps(self.grants).encode()


def _seed(root: Path, scope: str) -> DecisionRequest:
    root.mkdir(exist_ok=True)
    subject = DecisionSubject(
        run_id="same", step_id="step", attempt_id=scope, action="review", scope=scope
    )
    inputs = ReviewInputs(expires_at=datetime(2099, 1, 1, tzinfo=UTC))
    request = DecisionRequest.capture(root, "implement", subject, inputs)
    request = request.model_copy(update={"request_id": "a" * 32})
    with decision_transaction(root) as db:
        save_decision(db, request)
    return request


def _registry(root: Path, token: AccessToken) -> _Registry:
    grants: list[dict[str, object]] = []
    for name in ("one", "two", "excluded"):
        project = root / name
        _ = _seed(project, name)
        reader = "hidden" if name == "excluded" else "operator"
        grants.append(
            {
                "server_root": str(root),
                "project_root": str(project),
                "reader": ["client", "issuer", reader],
                "can_import": name == "one",
            }
        )
    return _Registry(root=root, grants=grants, token=token)


@pytest.fixture
def registry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Registry:
    root = tmp_path.resolve()
    monkeypatch.setenv("XDG_STATE_HOME", str(root / "state"))
    token = AccessToken(
        token="fixture",
        client_id="client",
        subject="operator",
        scopes=["cortex:queue:read", "cortex:queue:import"],
        claims={"iss": "issuer"},
    )
    registry = _registry(root, token)
    monkeypatch.setattr(queue, "read_administrator_policy", registry.read)
    monkeypatch.setattr(queue, "get_access_token", lambda: registry.token)
    monkeypatch.setattr(
        workflow_preview, "resolve_project_root_passively", AsyncMock(return_value=root)
    )
    patch_pipeline_handoff_project_root(monkeypatch, root)
    return registry


async def _query(**data: object) -> dict[str, object]:
    raw = await pipeline_handoff(operation="queue", data=data)
    return cast(dict[str, object], json.loads(raw))


def _first(result: dict[str, object]) -> dict[str, str]:
    return cast(list[dict[str, str]], result["items"])[0]


def _target(item: dict[str, str]) -> dict[str, str]:
    return {key: item[key] for key in ("project", "item_id", "revision")}


def _files(root: Path) -> dict[Path, bytes]:
    return {path: path.read_bytes() for path in root.rglob("*") if path.is_file()}


async def test_access_before_search(
    registry: _Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    before = _files(registry.root)
    seen: set[str] = set()

    def observe(root: Path) -> queue_sources.Inventory:
        seen.add(root.name)
        return queue_sources.project_queue(root)

    monkeypatch.setattr(queue, "project_queue", observe)

    first = await _query(limit=1)
    second = await _query(limit=1, cursor=first["cursor"])
    hidden = project_state_key(registry.root / "excluded")

    assert first["count"] == 2 and second["cursor"] is None
    assert _first(first)["item_id"] != _first(second)["item_id"]
    assert (await _query(search="excluded"))["count"] == 0
    assert (await _query(project=hidden)) == {"status": "unavailable"}
    assert seen == {"one", "two"} and hidden not in str(first)
    assert before == _files(registry.root)


async def test_recheck_detail_and_scope(registry: _Registry) -> None:
    items = await _query(search="ONE")
    target = _target(_first(items))
    assert await _query(search="ONE") == items
    detail = await _query(**target)
    stale = {**target, "revision": "d" * 64}
    unknown = {**target, "item_id": "0" * 64}
    assert detail["item"] == _first(items)
    assert (await _query(**stale))["status"] == "stale"
    assert (await _query(**unknown))["status"] == "unavailable"
    cursor = (await _query(limit=1))["cursor"]

    _ = registry.grants.pop(0)

    assert (await _query(**target)) == {"status": "unavailable"}
    assert (await _query(limit=1, cursor=cursor))["status"] == "stale_cursor"
    assert _first(await _query())["next_action"] == "request_operator_review"


async def test_cursor_expiry(
    registry: _Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    cursor = (await _query(limit=1))["cursor"]
    assert (await _query(limit=1, cursor=cursor, search="one"))[
        "status"
    ] == "stale_cursor"

    later = queue.decision_time() + timedelta(hours=1)
    monkeypatch.setattr(queue, "decision_time", lambda: later)

    assert (await _query(limit=1, cursor=cursor))["status"] == "stale_cursor"
    assert (await _query(limit=1))["count"] == len(registry.grants) - 1


@pytest.mark.parametrize(
    "data",
    [
        {"limit": 25},
        {"search": "x" * 129},
        {"search": "x" * 5000},
        {"project_root": "/untrusted"},
        {"item_id": "f" * 64},
        {"revision": "f" * 64},
        {"project": None, "item_id": "a" * 64, "revision": None},
    ],
)
async def test_reject_oversize_and_unbound(data: dict[str, object]) -> None:
    assert json.loads(queue.read_queue(Path.cwd(), data))["status"] == "error"


@pytest.mark.parametrize(
    "case",
    ["expired", "scope", "issuer", "duplicate", "relative", "unknown", "missing"],
)
async def test_invalid_access(registry: _Registry, case: str) -> None:
    if case == "expired":
        registry.token.expires_at = 1
    elif case == "scope":
        registry.token.scopes.clear()
    elif case == "issuer":
        registry.token.claims.clear()
    elif case == "duplicate":
        registry.grants.append(registry.grants[0])
    elif case == "relative":
        registry.grants[0]["project_root"] = "../other"
    elif case == "unknown":
        registry.grants.clear()
    else:
        registry.grants[0]["project_root"] = str(registry.root / "missing")

    result = await _query()

    if case == "missing":
        assert result["unavailable"] and result["count"] == 1
    else:
        assert result == {"status": "unavailable"}


async def test_changed_access_during_read(
    registry: _Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    def revoke(root: Path) -> queue_sources.Inventory:
        registry.grants[0]["can_import"] = False
        return queue_sources.project_queue(root)

    monkeypatch.setattr(queue, "project_queue", revoke)

    assert (await _query()) == {"status": "unavailable"}


async def _respond(item: dict[str, str], **extra: object) -> dict[str, object]:
    request = {
        **_target(item),
        "command": "respond",
        "request_id": item["request_id"],
        **extra,
    }
    raw = await pipeline_handoff(
        operation="decision", pipeline=item["pipeline"], data=request
    )
    return cast(dict[str, object], json.loads(raw))


def _attestation(project: Path, item: dict[str, str]) -> bytes:
    return json.dumps(
        [
            {
                "request_id": item["request_id"],
                "request_digest": item["evidence"],
                "responder": "operator",
                "kind": "operator",
                "project_root": str(project),
                "verdict": "approve",
                "expires_at": "2099-01-01T00:00:00Z",
                "feedback": "restricted sentinel",
            }
        ]
    ).encode()


async def test_authorized_response_only(
    registry: _Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = _first(await _query(search="one"))
    other = _first(await _query(search="two"))
    assert (await _respond(other)) == {"status": "unavailable"}
    assert (await _respond(item, verdict="approve")) == {"status": "unavailable"}
    assert (await _respond(item, revision="0" * 64)) == {"status": "stale"}
    assert (await _respond(item, item_id=other["item_id"])) == {"status": "unavailable"}
    assert (await _respond(item, request_id="d" * 32)) == {"status": "unavailable"}
    assert (await _respond(item))["error"] == "unverified_answer"

    def verified(_path: Path) -> bytes:
        return _attestation(registry.root / "one", item)

    monkeypatch.setattr(decision_authority, "read_administrator_policy", verified)
    result = await _respond(item)

    assert result["state"] == "answered"
    assert (await _respond(item)) == {"status": "stale"}
    assert (await _query(**_target(item))) == {"status": "stale"}
    assert _first(await _query(search="one"))["next_action"] == "consume_decision"
    assert "restricted sentinel" not in str([result, await _query()])


async def test_revocation_during_import_rolls_back(
    registry: _Registry, monkeypatch: pytest.MonkeyPatch
) -> None:
    item = _first(await _query(search="one"))

    def revoke(_path: Path) -> bytes:
        registry.grants[0]["can_import"] = False
        return _attestation(registry.root / "one", item)

    monkeypatch.setattr(decision_authority, "read_administrator_policy", revoke)

    assert await _respond(item) == {"status": "unavailable"}
    assert _first(await _query(search="one"))["state"] == "pending"
    assert await _respond(item) == {"status": "unavailable"}


async def test_missing_permission_or_store(registry: _Registry) -> None:
    item = _first(await _query(search="one"))
    registry.token.scopes.remove("cortex:queue:import")

    assert await _respond(item) == {"status": "unavailable"}

    registry.token.scopes.append("cortex:queue:import")
    empty = registry.root / "empty"
    empty.mkdir()
    registry.grants[0]["project_root"] = str(empty)
    assert await _respond(item, project=project_state_key(empty)) == {
        "status": "unavailable"
    }
    assert not list(empty.iterdir())
