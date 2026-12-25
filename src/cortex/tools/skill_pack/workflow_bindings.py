"""Validate skill workflow bindings and evaluate the documented predicate subset."""

import inspect
import re
from collections.abc import Callable
from functools import cache
from typing import cast

from pydantic import BaseModel, ConfigDict

from cortex.tools.skill_pack.models import SkillWorkflow, SkillWorkflowPhase

type Tool = Callable[..., object]
type Inputs = dict[str, dict[str, object]]


class WorkflowTool(BaseModel):
    """The operations and outputs actually available to a packaged workflow."""

    model_config = ConfigDict(frozen=True)
    call: Tool
    outputs: dict[str | None, frozenset[str]]
    required: dict[str, frozenset[str]] = {}
    optional: dict[str, frozenset[str]] = {}


type Registry = dict[str, Tool | WorkflowTool]


class _Predicate(BaseModel):
    producer: str | None = None
    field: str | None = None
    expected: bool | str

    def matches(self, values: dict[str, object]) -> bool:
        if self.field is None:
            return self.expected is True
        source = lookup(values, self.producer) if self.producer else values
        if not isinstance(source, dict):
            raise ValueError(f"Expected output object from {self.producer}")
        value = lookup(cast(dict[str, object], source), self.field)
        if type(value) is not type(self.expected):
            raise ValueError(f"Wrong predicate type for {self.field}")
        return value == self.expected


def lookup(values: dict[str, object], key: str) -> object:
    if key not in values or values[key] is None:
        raise ValueError(f"Missing workflow value {key}")
    return values[key]


def _predicate(expression: str) -> _Predicate:
    """Accept the bundled comparisons only. A missing field is always an error."""
    if expression in {"True", "False"}:
        return _Predicate(expected=expression == "True")
    boolean = re.fullmatch(r"(\w+) == (True|False)", expression)
    if boolean:
        return _Predicate(field=boolean[1], expected=boolean[2] == "True")
    status = re.fullmatch(r"(\w+)\.get\('status'\) == 'success'", expression)
    if status:
        return _Predicate(producer=status[1], field="status", expected="success")
    failure = re.fullmatch(r"not (\w+)\.get\('(\w+)', True\)", expression)
    if failure:
        return _Predicate(producer=failure[1], field=failure[2], expected=False)
    raise ValueError(f"Unsupported workflow condition {expression!r}")


def evaluate(expression: str, values: dict[str, object]) -> bool:
    return _predicate(expression).matches(values)


def _require_source(
    prior: dict[str, SkillWorkflowPhase],
    producer: str,
    field: str,
    guard: str | None,
    *,
    for_condition: bool = False,
) -> None:
    source = prior.get(producer)
    if source is None or field not in {*source.outputs, "status"}:
        raise ValueError(f"Missing producer for {producer}.{field}")
    if source.condition not in (None, "True", guard):
        raise ValueError(f"Producer {producer} may be skipped")
    if not source.required and not (
        for_condition
        and source.tool == "run_quality_gate"
        and field == "preflight_passed"
    ):
        raise ValueError(f"Optional producer {producer} may fail")


def _validate_condition(
    expression: str | None,
    prior: dict[str, SkillWorkflowPhase],
    phase: SkillWorkflowPhase,
    *,
    local: bool = False,
    retry: bool = False,
) -> None:
    if expression is None:
        return
    check = _predicate(expression)
    if check.field is None:
        return
    if check.field in {"status", "content", "file_path", "message"} and isinstance(
        check.expected, bool
    ):
        raise ValueError(f"Text field {check.field} cannot be compared to a Boolean")
    if local and not check.producer and check.field in phase.outputs:
        return
    if not local and check.producer:
        _require_source(
            prior,
            check.producer,
            check.field,
            phase.condition if retry else None,
            for_condition=True,
        )
        return
    raise ValueError(f"Condition references unavailable field {check.field}")


def split_source(source: str) -> tuple[str, str]:
    producer, _, field = source.partition(".")
    if not producer.isidentifier() or not field.isidentifier():
        raise ValueError(f"Malformed input {source}")
    return producer, field


def _arguments(
    phase: SkillWorkflowPhase, prior: dict[str, SkillWorkflowPhase], supplied: Inputs
) -> dict[str, object]:
    kwargs = dict(supplied.get(phase.name, {}))
    targets = set(phase.inputs.values())
    if "ctx" in kwargs or "operation" in kwargs or targets & {"ctx", "operation"}:
        raise ValueError("Cannot override workflow operation or context")
    if len(targets) != len(phase.inputs):
        raise ValueError("Duplicate workflow argument binding")
    if phase.operation is not None:
        kwargs["operation"] = phase.operation
    for key, target in phase.inputs.items():
        producer, field = split_source(key)
        _require_source(prior, producer, field, phase.condition)
        kwargs[target] = None
    return kwargs


def _validate_arguments(
    tool: WorkflowTool, phase: SkillWorkflowPhase, kwargs: dict[str, object]
) -> None:
    operation = phase.operation
    if operation is None:
        return
    required = tool.required.get(operation, frozenset())
    allowed = required | tool.optional.get(operation, frozenset()) | {"operation"}
    if unknown := sorted(kwargs.keys() - allowed):
        raise ValueError(f"Unexpected arguments {unknown} for {phase.tool}.{operation}")
    linked = set(phase.inputs.values())
    if missing := sorted(required - kwargs.keys()):
        raise ValueError(f"Missing arguments {missing} for {phase.tool}.{operation}")
    for name, value in kwargs.items():
        if name not in linked and (not isinstance(value, str) or not value.strip()):
            raise ValueError(f"Expected nonempty string for {name}")
    if any(key.endswith(".preflight_passed") for key in phase.inputs):
        raise ValueError("Boolean gate output cannot bind to a text argument")


def _binding(
    tool: WorkflowTool | Tool, phase: SkillWorkflowPhase, kwargs: dict[str, object]
) -> Tool:
    if isinstance(tool, WorkflowTool):
        outputs = tool.outputs.get(phase.operation)
        if outputs is None:
            raise ValueError(f"Unsupported operation {phase.operation} on {phase.tool}")
        missing = sorted(set(phase.outputs) - outputs)
        if missing:
            raise ValueError(f"{phase.tool} cannot produce {missing}")
        _validate_arguments(tool, phase, kwargs)
        function = tool.call
    else:
        function = tool
    if isinstance(tool, WorkflowTool) and phase.tool == "think":
        raise ValueError("think does not publish a workflow outcome")
    _ = inspect.signature(function).bind(**kwargs)
    return function


def bind_workflow(
    workflow: SkillWorkflow, registry: Registry, supplied: Inputs
) -> dict[str, Tool]:
    """Check the entire path before dispatching the first tool."""
    if workflow.mode != "sequential" or not workflow.phases:
        raise ValueError("Expected a nonempty sequential workflow")
    prior: dict[str, SkillWorkflowPhase] = {}
    calls: dict[str, Tool] = {}
    for phase in workflow.phases:
        if not phase.name.isidentifier() or phase.name in prior:
            raise ValueError(f"Invalid or duplicate phase {phase.name}")
        tool = registry.get(phase.tool)
        if tool is None:
            raise ValueError(f"Tool not in registry: {phase.tool}")
        try:
            _validate_condition(phase.condition, prior, phase)
            _validate_condition(phase.success_condition, prior, phase, local=True)
            kwargs = _arguments(phase, prior, supplied)
            calls[phase.name] = _binding(tool, phase, kwargs)
            prior[phase.name] = phase
            _validate_condition(phase.retry_condition, prior, phase, retry=True)
        except (ValueError, TypeError) as exc:
            raise ValueError(f"{phase.name}: {exc}") from exc
    if unknown := sorted(supplied.keys() - prior.keys()):
        raise ValueError(f"Unknown input phases {unknown}")
    return calls


def _plan_binding(call: Tool) -> WorkflowTool:
    # AI: Only text fields guaranteed by a successful create can feed later calls.
    status = frozenset({"status"})
    return WorkflowTool(
        call=call,
        outputs={
            "create": status | {"file_path", "message"},
            "register": status,
            "complete": status,
        },
        required={
            "create": frozenset({"title", "content"}),
            "register": frozenset({"plan_title", "description"}),
            "complete": frozenset({"plan_title", "summary"}),
        },
        optional={
            "create": frozenset({"slug"}),
            "register": frozenset({"plan_file_name"}),
            "complete": frozenset(
                {"plan_file_name", "progress_entry", "completion_date"}
            ),
        },
    )


@cache
def installed_tools() -> Registry:
    """Load only the supported operations on lazily imported MCP functions."""
    from cortex.tools.execution.pre_commit_zero_arg_tools import (
        autofix,
        run_quality_gate,
    )
    from cortex.tools.files.crud_operations import manage_file
    from cortex.tools.plans.plan import plan
    from cortex.tools.session.sequential_thinking import think

    status = frozenset({"status"})
    return {
        "run_quality_gate": WorkflowTool(
            call=run_quality_gate, outputs={None: status | {"preflight_passed"}}
        ),
        "autofix": WorkflowTool(call=autofix, outputs={None: status}),
        "plan": _plan_binding(plan),
        "think": WorkflowTool(call=think, outputs={None: frozenset()}),
        "manage_file": WorkflowTool(
            call=manage_file,
            outputs={"read": status | {"content"}, "write": status},
            required={"write": frozenset({"file_name", "content"})},
            optional={
                "read": frozenset({"file_name"}),
                "write": frozenset({"change_description"}),
            },
        ),
    }
