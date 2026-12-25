"""Real handoff publication, outcome projection and contract discovery."""

import json
from pathlib import Path

import pytest

from cortex.core.phase_outcomes import FAILURE_ALIASES, SUCCESS_ALIASES
from cortex.tools.session import pipeline_handoff_io
from cortex.tools.session.phase_contracts import RESULT_MODELS
from cortex.tools.session.pipeline_handoff import pipeline_handoff
from tests.tools.phase_result_test_support import (
    call,
    evidence_snapshot,
    publication_dir,
    read_object,
)

pytest_plugins = ("tests.tools.phase_result_test_support",)
pytestmark = pytest.mark.asyncio

_CODE = {"step_fully_complete": True, "files_changed": ["main.py"]}


async def _resume() -> list[str]:
    response = json.loads(
        await pipeline_handoff(operation="resume", pipeline="implement")
    )
    return list(response["completed_phases"])


@pytest.mark.parametrize(
    "status",
    [
        None,
        False,
        1,
        {},
        ["complete"],
        "",
        "unavailable",
        "invalid",
        "pending",
        "pass ",
    ],
)
async def test_bad_outcome_has_no_publication(
    publication_root: Path, monkeypatch: pytest.MonkeyPatch, status: object
) -> None:
    monkeypatch.setenv("CORTEX_EXPERIENCE_RECORDING", "1")
    _ = await call("mark_running")
    directory = publication_dir(publication_root)
    history = (directory / "pipeline.log").read_bytes()

    result = await call("write", {**_CODE, "status": status})

    assert result["status"] == "error"
    assert (directory / "pipeline.log").read_bytes() == history
    assert read_object(directory / "code-result.json")["phase_status"] == "running"
    assert await _resume() == []


@pytest.mark.parametrize(
    ("status", "complete", "expected"),
    [
        *((alias, True, "completed") for alias in sorted(SUCCESS_ALIASES)),
        *((alias, False, "failed") for alias in sorted(FAILURE_ALIASES)),
        ("PASSED", True, "completed"),
        ("passed", False, "running"),
        ("running", False, "running"),
    ],
)
async def test_alias_projection_and_exact_replay_agree(
    publication_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
    complete: bool,
    expected: str,
) -> None:
    monkeypatch.setenv("CORTEX_EXPERIENCE_RECORDING", "1")
    data = {**_CODE, "status": status, "step_fully_complete": complete}
    directory = publication_dir(publication_root)

    assert (await call("write", data))["status"] == "ok"
    assert (await call("replay_result", data))["status"] == "exact"

    result = read_object(directory / "code-result.json")
    assert result["phase_status"] == expected
    assert json.loads((directory / "pipeline.log").read_text())["status"] == expected
    assert (await call("status"))["phases"] == {"code": expected}
    assert await _resume() == (["code"] if expected == "completed" else [])


@pytest.mark.parametrize(
    ("pipeline", "phase", "data"),
    [
        ("implement", "code", {"step_fully_complete": "true", "files_changed": []}),
        ("implement", "code", {**_CODE, "tests_passed": False}),
        ("implement", "code", {**_CODE, "error": "failure"}),
        ("implement", "code", {**_CODE, "phase_status": "completed"}),
        ("implement", "select", {"selected_step": "  "}),
        ("implement", "review", {"review_outcome": "no_gaps", "gaps": ["gap"]}),
        ("implement", "review", {"review_outcome": "gaps_found", "gaps": []}),
        (
            "implement",
            "verify",
            {"roadmap_check": "failed", "progress_check": "passed"},
        ),
        (
            "implement",
            "finalize",
            {"memory_bank_updated": False, "roadmap_entry": "removed"},
        ),
        (
            "implement",
            "fix",
            {"quality_passed": False, "tests_passed": True, "docs_passed": True},
        ),
        ("commit", "validate", {"timestamps_valid": True, "roadmap_sync_valid": False}),
        ("commit", "checks", {"preflight_passed": "true"}),
        ("commit", "docs", {"docs_phase_passed": False, "roadmap_sync_warning": True}),
        ("commit", "code", _CODE),
    ],
)
async def test_invalid_evidence_cannot_advance(
    publication_root: Path, pipeline: str, phase: str, data: dict[str, object]
) -> None:
    result = await call(
        "write", {"status": "success", **data}, pipeline=pipeline, phase=phase
    )

    assert result["status"] == "error"
    assert not any(publication_root.rglob("pipeline.log"))


@pytest.mark.parametrize(
    ("pipeline", "phase", "data", "expected"),
    [
        (
            "implement",
            "review",
            {"review_outcome": "gaps_found", "gaps": ["missing evidence"]},
            "failed",
        ),
        (
            "implement",
            "finalize",
            {"memory_bank_updated": True, "roadmap_entry": "kept"},
            "running",
        ),
        (
            "implement",
            "fix",
            {"tests_passed": True, "quality_passed": True, "docs_passed": True},
            "completed",
        ),
        (
            "commit",
            "docs",
            {
                "docs_phase_passed": False,
                "timestamps_valid": True,
                "roadmap_sync_warning": True,
            },
            "completed",
        ),
        (
            "commit",
            "validate",
            {"timestamps_valid": True, "roadmap_sync_valid": True},
            "completed",
        ),
    ],
)
async def test_semantic_phase_outcomes(
    publication_root: Path,
    pipeline: str,
    phase: str,
    data: dict[str, object],
    expected: str,
) -> None:
    result = await call(
        "write", {"status": "complete", **data}, pipeline=pipeline, phase=phase
    )

    assert result["status"] == "ok"
    assert read_object(Path(str(result["result_file"])))["phase_status"] == expected


async def test_tasks_and_config_do_not_certify_work(publication_root: Path) -> None:
    assert (await call("write_task", {"selected_step": False}))["status"] == "error"
    assert (await call("write", {"selected_step": "demo"}))["status"] == "ok"
    assert (await call("read"))["selected_step"] == "demo"
    for operation in ("write", "write_result", "write_task"):
        result = await call(
            operation, {"force_fresh": True}, pipeline="commit", phase="checks"
        )
        assert result["status"] == "ok"
    assert not any(publication_root.rglob("pipeline.log"))
    assert not any(publication_root.rglob("*-result.json"))
    assert (await call("init", {"phases": {"code": _CODE}}))["status"] == "error"


async def test_guidance_tracks_all_published_contracts(publication_root: Path) -> None:
    for pipeline, phases in RESULT_MODELS.items():
        for phase, model in phases.items():
            guidance = await call("contract", pipeline=pipeline, phase=phase)
            required = [
                key for key, field in model.model_fields.items() if field.is_required()
            ]
            assert guidance["success_required"] == required
            assert guidance["success"] == sorted(SUCCESS_ALIASES)
            assert guidance["failure"] == sorted(FAILURE_ALIASES)
            assert guidance["running"] == "running"
            assert (
                await call(
                    "write", {"status": "passed"}, pipeline=pipeline, phase=phase
                )
            )["status"] == "error"
    assert (await call("contract"))["task_required"] == ["selected_step"]
    assert (await call("contract", phase="checks"))["status"] == "error"


async def test_legacy_embedded_configuration_replays_without_rewriting(
    publication_root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data = {**_CODE, "status": "passed", "reflection": True, "force_fresh": True}
    with monkeypatch.context() as historical:
        historical.setattr(
            pipeline_handoff_io,
            "PHASE_CONFIG_KEYS",
            pipeline_handoff_io.PHASE_CONFIG_KEYS - {"reflection"},
        )
        assert (await call("write", data))["status"] == "ok"
    before = evidence_snapshot(publication_root)

    assert (await call("verify_result", data))["status"] == "exact"
    assert (await call("replay_result", data))["status"] == "exact"
    changed = await call("replay_result", {**data, "reflection": False})
    assert changed["status"] == "conflicting"
    assert evidence_snapshot(publication_root) == before


@pytest.mark.parametrize("operation", ["write", "write_result", "write_task"])
@pytest.mark.parametrize("combined", [True, False])
async def test_bad_config_refused_before_publication(
    publication_root: Path, operation: str, combined: bool
) -> None:
    fields = {"status": "passed", "preflight_passed": True} if combined else {}
    data = {**fields, "force_fresh": "false"}

    result = await call(operation, data, pipeline="commit", phase="checks")

    assert result["status"] == "error"
    assert not any(publication_root.rglob("*-task.json"))
    assert not any(publication_root.rglob("pipeline.log"))


@pytest.mark.parametrize(
    ("phase", "data", "expected"),
    [
        ("coverage", {"status": "skipped"}, "pending"),
        ("tests", {"status": "redirect"}, "pending"),
        ("tests", {"status": "skipped"}, "pending"),
        ("coverage", {"status": "tests_failing"}, "failed"),
        ("tests", {"status": "passed", "pass_rate": 1.0}, "completed"),
        (
            "coverage",
            {"status": "passed", "final_coverage": 0.96, "tests_added": ["test_one"]},
            "completed",
        ),
        (
            "diagnosis",
            {
                "status": "complete",
                "change_scope": "mixed",
                "targets": ["tests"],
                "mcp_available": False,
            },
            "failed",
        ),
    ],
)
async def test_fix_uses_its_producers_actual_fields(
    publication_root: Path, phase: str, data: dict[str, object], expected: str
) -> None:
    result = await call("write", data, phase=phase, pipeline="fix")
    assert result["status"] == "ok"
    assert read_object(Path(str(result["result_file"])))["phase_status"] == expected
    assert (await call("status", pipeline="fix"))["phases"] == {phase: expected}


@pytest.mark.parametrize(
    ("phase", "data"),
    [
        ("tests", {"status": "passed", "pass_rate": 0.99}),
        ("quality", {"status": "skipped"}),
        ("coverage", {"status": "passed", "final_coverage": 0.99, "tests_added": []}),
        ("coverage", {"status": "passed", "final_coverage": 1.1, "tests_added": 1}),
        ("coverage", {"scope": "mixed", "coverage": 1, "coverage_threshold": 0.9}),
        ("quality", {"scope": "unrecognized"}),
    ],
)
async def test_invalid_fix_results_and_bootstrap_are_refused(
    publication_root: Path, phase: str, data: dict[str, object]
) -> None:
    result = await call("write", data, phase=phase, pipeline="fix")
    assert result["status"] == "error"
    assert not any(publication_root.rglob("pipeline.log"))


async def test_fix_coverage_bootstrap_is_a_task(publication_root: Path) -> None:
    data: dict[str, object] = {
        "scope": "source_changed",
        "coverage": 0.85,
        "coverage_threshold": 0.9,
        "coverage_gaps": [],
    }
    written = await call("write", data, phase="coverage", pipeline="fix")
    task = await call("read", phase="coverage", pipeline="fix")
    guidance = await call("contract", phase="coverage", pipeline="fix")

    assert "task_file" in written and guidance["task_required"] == list(data)
    assert all(task[key] == value for key, value in data.items())
    assert not any(publication_root.rglob("pipeline.log"))
