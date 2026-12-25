"""Workflow validation covers the installed registry before any tool invocation."""

import json
from unittest.mock import Mock, patch

import pytest

from cortex.tools.skill_pack.models import (
    SkillPackManifest,
    SkillWorkflow,
    SkillWorkflowPhase,
)
from cortex.tools.skill_pack.operations import (
    execute_sequential_workflow,
    load_shipped_manifests,
    skill_pack,
)
from cortex.tools.skill_pack.workflow_bindings import evaluate


def _pack(*phases: SkillWorkflowPhase) -> SkillPackManifest:
    return SkillPackManifest(
        name="fixture",
        description="contract",
        workflow=SkillWorkflow(phases=list(phases)),
    )


_GATE = SkillWorkflowPhase(
    name="probe",
    tool="run_quality_gate",
    outputs=["preflight_passed"],
    success_condition="preflight_passed == True",
)


@pytest.mark.parametrize(
    ("pack", "reason"),
    [
        ("evaluation", "run_tool_evaluation"),
        ("planning", "plan_file_name"),
        ("refactoring", "target_files"),
    ],
)
def test_unavailable_bundled_workflow_refuses_before_dispatch(
    pack: str, reason: str
) -> None:
    manifest = next(item for item in load_shipped_manifests() if item.name == pack)
    with patch("cortex.tools.skill_pack.operations._call_tool") as dispatch:
        result = execute_sequential_workflow(manifest)
    assert not result.passed and result.iterations == 0
    assert reason in str(result.error)
    dispatch.assert_not_called()


@pytest.mark.asyncio
async def test_bundled_quality_uses_real_bindings_and_handles_recovery() -> None:
    replies = [
        {"status": "error", "preflight_passed": False},
        {"status": "success"},
        {"status": "success", "preflight_passed": True},
    ]
    with patch(
        "cortex.tools.skill_pack.operations._call_tool", side_effect=replies
    ) as dispatch:
        result = json.loads(await skill_pack(operation="execute", pack_name="quality"))
    assert result["passed"] is True
    assert dispatch.call_count == 3
    assert [item["name"] for item in result["phases"]] == [
        "gate_1",
        "autofix",
        "gate_2",
    ]


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"tool": "unknown"}, "not in registry"),
        ({"operation": "unknown"}, "Unsupported operation"),
        ({"outputs": ["missing"]}, "cannot produce"),
        ({"name": "probe"}, "duplicate"),
        ({"inputs": {"probe.invalid": "value"}}, "Missing producer"),
        ({"inputs": {"probe.status": "ctx"}}, "override"),
        ({"inputs": {"probe.status": "x", "probe.preflight_passed": "x"}}, "Duplicate"),
        ({"inputs": {"probe.status": "x"}}, "unexpected keyword"),
        ({"condition": "unknown.get('status') == 'success'"}, "Missing producer"),
        ({"condition": "probe.__class__"}, "Unsupported workflow condition"),
        ({"success_condition": "missing == True"}, "unavailable field"),
        ({"retry_condition": "print('side effect')"}, "Unsupported workflow condition"),
    ],
)
def test_bad_later_phase_cannot_start_an_earlier_tool(
    change: dict[str, object], reason: str
) -> None:
    consumer = SkillWorkflowPhase(name="fix", tool="autofix").model_copy(update=change)
    with patch("cortex.tools.skill_pack.operations._call_tool") as dispatch:
        result = execute_sequential_workflow(_pack(_GATE, consumer))
    assert not result.passed and reason in str(result.error)
    dispatch.assert_not_called()


@pytest.mark.parametrize("condition", [None, "False", "True"])
def test_conditional_producer_requires_matching_guard(condition: str | None) -> None:
    producer = _GATE.model_copy(update={"condition": "False"})
    consumer = SkillWorkflowPhase(
        name="write",
        tool="manage_file",
        operation="read",
        condition=condition,
        inputs={"probe.status": "file_name"},
    )
    with patch("cortex.tools.skill_pack.operations._call_tool") as dispatch:
        result = execute_sequential_workflow(_pack(producer, consumer))
    assert result.passed is (condition == "False")
    if not result.passed:
        assert "may be skipped" in str(result.error)
    dispatch.assert_not_called()


@pytest.mark.parametrize(
    ("phase", "inputs", "reason"),
    [
        (_GATE, {"invalid": {}}, "Unknown input phases"),
        (_GATE, {"probe": {"operation": "other"}}, "override"),
        (
            SkillWorkflowPhase(name="create", tool="plan", operation="create"),
            {},
            "Missing arguments",
        ),
    ],
)
def test_caller_bindings_are_checked_before_dispatch(
    phase: SkillWorkflowPhase, inputs: dict[str, dict[str, object]], reason: str
) -> None:
    result = execute_sequential_workflow(_pack(phase), phase_inputs=inputs)
    assert not result.passed and result.iterations == 0
    assert reason in str(result.error)


@pytest.mark.parametrize(
    "reply",
    [
        {"status": "running", "preflight_passed": True},
        {"status": "unknown", "preflight_passed": True},
        {"status": "error", "preflight_passed": True},
        {"status": "success", "preflight_passed": 1},
        {"status": "success"},
        [],
    ],
)
def test_required_failure_blocks_unrelated_later_success(reply: object) -> None:
    mock = Mock(return_value=reply)
    next_phase = SkillWorkflowPhase(name="never", tool="autofix")
    with patch(
        "cortex.tools.skill_pack.operations._get_tool_registry",
        return_value={"run_quality_gate": mock, "autofix": mock},
    ):
        result = execute_sequential_workflow(_pack(_GATE, next_phase))
    assert not result.passed
    assert result.phases[-1].skipped
    mock.assert_called_once()


@pytest.mark.parametrize("values", [{}, {"flag": None}, {"flag": "false"}])
def test_missing_or_non_boolean_condition_is_an_error(
    values: dict[str, object],
) -> None:
    with pytest.raises(ValueError):
        _ = evaluate("not producer.get('flag', True)", {"producer": values})


def test_missing_runtime_output_stops_dispatch() -> None:
    producer = SkillWorkflowPhase(
        name="data", tool="manage_file", operation="read", outputs=["content"]
    )
    with patch(
        "cortex.tools.skill_pack.operations._call_tool",
        return_value={"status": "success"},
    ) as dispatch:
        result = execute_sequential_workflow(_pack(producer, _GATE))
    assert not result.passed and "content" in str(result.error)
    dispatch.assert_called_once()


@pytest.mark.parametrize(
    ("parameters", "reason"),
    [
        ({"content": "ignored"}, "Unexpected arguments"),
        ({"file_name": 1}, "nonempty string"),
        ({"file_name": ""}, "nonempty string"),
    ],
)
def test_operation_specific_arguments_are_checked_before_first_call(
    parameters: dict[str, object], reason: str
) -> None:
    reader = SkillWorkflowPhase(name="read", tool="manage_file", operation="read")
    with patch("cortex.tools.skill_pack.operations._call_tool") as dispatch:
        result = execute_sequential_workflow(
            _pack(_GATE, reader), phase_inputs={"read": parameters}
        )
    assert not result.passed and reason in str(result.error)
    dispatch.assert_not_called()


@pytest.mark.parametrize(
    ("phase", "reason"),
    [
        (
            SkillWorkflowPhase(name="think", tool="think"),
            "does not publish",
        ),
        (
            SkillWorkflowPhase(
                name="read",
                tool="manage_file",
                operation="read",
                inputs={"probe.preflight_passed": "file_name"},
            ),
            "Boolean gate output",
        ),
        (
            SkillWorkflowPhase(
                name="read",
                tool="manage_file",
                operation="read",
                outputs=["content"],
                success_condition="content == True",
            ),
            "Text field",
        ),
    ],
)
def test_known_field_types_reject_incompatible_bindings(
    phase: SkillWorkflowPhase, reason: str
) -> None:
    with patch("cortex.tools.skill_pack.operations._call_tool") as dispatch:
        result = execute_sequential_workflow(_pack(_GATE, phase))
    assert not result.passed and reason in str(result.error)
    dispatch.assert_not_called()


def test_optional_source_cannot_supply_a_required_value() -> None:
    optional = _GATE.model_copy(update={"required": False})
    consumer = SkillWorkflowPhase(
        name="read",
        tool="manage_file",
        operation="read",
        inputs={"probe.status": "file_name"},
    )
    with patch("cortex.tools.skill_pack.operations._call_tool") as dispatch:
        result = execute_sequential_workflow(_pack(optional, consumer))
    assert "Optional producer" in str(result.error)
    dispatch.assert_not_called()


@pytest.mark.asyncio
async def test_async_tool_and_internal_dispatcher_share_event_loop() -> None:
    async def gate() -> dict[str, object]:
        return {"status": "passed", "preflight_passed": True}

    with patch(
        "cortex.tools.skill_pack.operations._get_tool_registry",
        return_value={"run_quality_gate": gate, "autofix": Mock()},
    ):
        result = json.loads(await skill_pack(operation="execute", pack_name="quality"))
    assert result["passed"] and result["iterations"] == 2


def test_empty_workflow_cannot_succeed() -> None:
    result = execute_sequential_workflow(_pack())
    assert not result.passed and "nonempty" in str(result.error)


def test_predicate_requires_an_output_object() -> None:
    with pytest.raises(ValueError, match="output object"):
        _ = evaluate("prior.get('status') == 'success'", {"prior": 1})
