"""No workspace input can stand in for an independently attested decision."""

import json
from pathlib import Path

import pytest
from fastmcp.server.auth.auth import AccessToken

from cortex.experience import decision_authority as authority

_REQUEST = "a" * 32
_DIGEST = "f" * 64
_PRIVATE = "confidential review sentinel"


def attest(
    monkeypatch: pytest.MonkeyPatch, root: Path, count: int = 1, /, **changes: str
) -> None:
    row = {
        "request_id": _REQUEST,
        "request_digest": _DIGEST,
        "project_root": str(root.resolve()),
        "responder": "reviewer",
        "kind": "operator",
        "verdict": "revise",
        "expires_at": "2099-05-05T00:00:00Z",
        "feedback": _PRIVATE,
        "feedback_reader": ["client", "issuer", "editor"],
        **changes,
    }

    def host_reader(path: Path) -> bytes:
        assert str(path) == "/etc/cortex-operator-decisions.json"
        return json.dumps([row] * count).encode()

    monkeypatch.setattr(authority, "read_administrator_policy", host_reader)


@pytest.mark.parametrize("kind", ["operator", "system"])
def test_attested_answer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    attest(monkeypatch, tmp_path, kind=kind)

    answer = authority.verified_answer(tmp_path, _REQUEST, _DIGEST)

    assert answer.kind == kind
    assert answer.verdict == "revise"
    assert _PRIVATE not in answer.model_dump_json()


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("kind", "agent"),
        ("verdict", "push"),
        ("project_root", "wrong"),
        ("request_id", "b" * 32),
        ("request_digest", "e" * 64),
        ("expires_at", "2020-01-01T00:00:00Z"),
        ("expires_at", "2099-01-01T00:00:00"),
        ("allow", "yes"),
        ("responder", "  "),
    ],
)
def test_untrusted_attestation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, field: str, value: str
) -> None:
    attest(monkeypatch, tmp_path, **{field: value})

    with pytest.raises(PermissionError):
        _ = authority.verified_answer(tmp_path, _REQUEST, _DIGEST)


def test_conflicting_attestations(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    attest(monkeypatch, tmp_path, 2)

    with pytest.raises(PermissionError):
        _ = authority.verified_answer(tmp_path, _REQUEST, _DIGEST)


def test_feedback_is_private(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    attest(monkeypatch, tmp_path)
    answer = authority.verified_answer(tmp_path, _REQUEST, _DIGEST)
    token = AccessToken(
        token="fixture",
        client_id="client",
        scopes=[],
        subject="editor",
        claims={"iss": "issuer"},
    )
    monkeypatch.setattr(authority, "get_access_token", lambda: token)

    with pytest.raises(PermissionError):
        _ = authority.protected_feedback(tmp_path, _REQUEST, _DIGEST, answer)
    token.scopes.append("cortex:decisions:feedback")
    assert authority.protected_feedback(tmp_path, _REQUEST, _DIGEST, answer) == _PRIVATE
    attest(monkeypatch, tmp_path, feedback="changed")
    with pytest.raises(PermissionError):
        _ = authority.protected_feedback(tmp_path, _REQUEST, _DIGEST, answer)
