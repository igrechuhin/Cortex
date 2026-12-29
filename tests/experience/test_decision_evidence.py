"""Immutable review subjects, storage integrity and restart."""

import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest

from cortex.experience import decision_evidence as evidence
from cortex.experience import decision_store as store

SUBJECT = evidence.DecisionSubject(
    run_id="run",
    step_id="step",
    attempt_id="attempt",
    action="review",
    scope="plan:example",
)
EXPIRY = datetime(2099, 1, 1, tzinfo=UTC)


def test_complete_request_round_trip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _ = (tmp_path / "plan").write_text("plan")
    _ = (tmp_path / "file").write_bytes(b"")
    inputs = evidence.ReviewInputs(
        plan="plan",
        materials=("file", "absent"),
        expires_at=EXPIRY,
        candidate=evidence.Candidate.STAGED,
    )

    def candidate(root: Path, *args: str) -> bytes:
        assert root == tmp_path.resolve()
        return b"a" * 40 if args[0] == "rev-parse" else b"b" * 40

    monkeypatch.setattr(evidence, "runtime_git", candidate)
    request = evidence.DecisionRequest.capture(tmp_path, "commit", SUBJECT, inputs)

    with store.decision_transaction(tmp_path) as connection:
        store.save_decision(connection, request)
    with store.decision_transaction(tmp_path) as connection:
        result = store.stored_decision(connection, request.request_id)

    assert result and result[0] == request
    assert result[1].state == store.ReviewState.PENDING
    assert request.manifest.commit == "a" * 40
    assert request.manifest.staged_tree == "b" * 40
    empty, absent = request.manifest.files
    assert empty.exists and empty.sha256
    assert not absent.exists and absent.sha256 is None


@pytest.mark.parametrize(
    "name", ["missing", "/etc/passwd", "../outside", "./file", "link"]
)
def test_review_plan_must_be_a_regular_project_file(tmp_path: Path, name: str) -> None:
    _ = (tmp_path / "file").write_bytes(b"")
    (tmp_path / "link").symlink_to("file")
    inputs = evidence.ReviewInputs(expires_at=EXPIRY, plan=name)

    with pytest.raises(ValueError):
        _ = evidence.DecisionRequest.capture(tmp_path, "implement", SUBJECT, inputs)


def test_incomplete_candidate_or_expired_request(tmp_path: Path) -> None:
    valid = evidence.ReviewInputs(expires_at=EXPIRY)
    expired = evidence.ReviewInputs(expires_at=datetime(2000, 1, 1, tzinfo=UTC))

    with pytest.raises(ValueError, match="staged tree"):
        _ = evidence.DecisionRequest.capture(tmp_path, "commit", SUBJECT, valid)
    with pytest.raises(ValueError, match="expired"):
        _ = evidence.DecisionRequest.capture(tmp_path, "implement", SUBJECT, expired)


def test_atomic_creation_and_corruption(tmp_path: Path) -> None:
    inputs = evidence.ReviewInputs(expires_at=EXPIRY)
    request = evidence.DecisionRequest.capture(tmp_path, "implement", SUBJECT, inputs)

    with (
        pytest.raises(sqlite3.IntegrityError),
        store.decision_transaction(tmp_path) as connection,
    ):
        store.save_decision(connection, request)
        store.save_decision(connection, request)
    with store.decision_transaction(tmp_path) as connection:
        assert store.stored_decision(connection, request.request_id) is None
        store.save_decision(connection, request)
        _ = connection.execute("UPDATE decision_requests SET checksum = 'edited'")
        with pytest.raises(ValueError, match="Invalid decision"):
            _ = store.stored_decision(connection, request.request_id)


def test_refusals_are_bounded(tmp_path: Path) -> None:
    with store.decision_transaction(tmp_path) as connection:
        for _index in range(5):
            store.record_refusal(connection, "example", store.Refusal.UNKNOWN)
        assert connection.execute(
            "SELECT count(*) FROM decision_refusals"
        ).fetchone() == (1,)
