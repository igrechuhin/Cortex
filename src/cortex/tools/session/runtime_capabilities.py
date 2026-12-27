"""Bounded, versioned evidence for checking a workflow on a live server."""

from typing import Annotated, Self

from pydantic import BaseModel, Field, model_validator

from cortex.discovery.published_inventory import published_tool_names
from cortex.experience.workflow_identity import digest
from cortex.tools.models_base import StrictBaseModel

from .phase_contracts import RESULT_MODELS, contract_models, phase_guidance
from .readiness_capabilities import Capabilities
from .runtime_build import LOADED_BUILD, LOADED_REVISION

type Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
type Revision = Annotated[str, Field(pattern=r"^[a-f0-9]{40}$")]


class WorkflowSurface(StrictBaseModel):
    version: int = Field(ge=1, le=1)
    tools: list[str] | None
    handoff: list[str]
    plan: list[str]
    phases: dict[str, Digest]

    def fingerprint(self) -> str | None:
        if self.tools is None:
            return None
        return digest(
            {
                "version": self.version,
                "tools": sorted(self.tools),
                "handoff": sorted(self.handoff),
                "plan": sorted(self.plan),
                "phases": self.phases,
            }
        )


class RuntimeEvidence(StrictBaseModel):
    """Separate loaded code identity from the capabilities visible to this caller."""

    build: Digest | None
    revision: Revision | None
    surface: WorkflowSurface
    fingerprint: Digest | None

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if self.fingerprint != self.surface.fingerprint():
            raise ValueError("Inconsistent runtime evidence")
        return self


def runtime_evidence(inventory: Capabilities) -> RuntimeEvidence:
    """Only publish public tool names, even if extensions have been loaded."""
    tools = inventory.tools
    surface = WorkflowSurface(
        version=1,
        tools=(
            None
            if tools is None
            else sorted(tools.intersection(published_tool_names()))
        ),
        handoff=sorted(inventory.handoff),
        plan=sorted(inventory.plan),
        phases={
            f"{pipeline}/{phase}": contract_digest(pipeline, phase)
            for pipeline, phases in RESULT_MODELS.items()
            for phase in phases
        },
    )
    return RuntimeEvidence(
        build=LOADED_BUILD,
        revision=LOADED_REVISION,
        surface=surface,
        fingerprint=surface.fingerprint(),
    )


def _contract_schema(model: type[BaseModel]) -> dict[str, object]:
    schema = model.model_json_schema()
    # AI: declaration order and the Python class name do not affect the wire format.
    _ = schema.pop("title", None)
    schema["required"] = sorted(
        key for key, field in model.model_fields.items() if field.is_required()
    )
    return schema


def contract_digest(pipeline: str, phase: str) -> str:
    """Include field types and constraints in addition to public phase guidance."""
    result, task, checks = contract_models(pipeline, phase)
    guidance = phase_guidance(pipeline, phase)
    # AI: the schemas already include the canonical required fields.
    del guidance["task_required"], guidance["success_required"]
    return digest(
        {
            "guidance": guidance,
            "result": _contract_schema(result),
            "task": _contract_schema(task) if task else None,
            "checks": _contract_schema(checks),
        }
    )
