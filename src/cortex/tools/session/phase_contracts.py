"""Typed evidence for built-in handoff phases and their agent-visible guidance."""

from enum import StrEnum
from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    ValidationError,
    field_validator,
)

from cortex.core.phase_outcomes import (
    DECISION_STATES,
    FAILURE_ALIASES,
    SUCCESS_ALIASES,
    PhaseStatus,
    phase_outcome,
)
from cortex.services.framework_adapters.base import CoverageGap

type _Text = Annotated[str, Field(min_length=1, pattern=r"\S")]


class _Evidence(BaseModel):
    """Allow phase-specific diagnostics without accepting contradictory evidence."""

    model_config = ConfigDict(extra="allow", hide_input_in_errors=True)
    status: _Text
    error: None = None

    def outcome(self) -> PhaseStatus:
        return PhaseStatus.COMPLETED


class _ChecksSummary(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)
    coverage: float | None = Field(
        default=None, strict=True, ge=0, le=100, allow_inf_nan=False
    )
    quality_gate_passed: StrictBool = True
    preflight_passed: StrictBool = True
    tests_passed: StrictBool = True

    @field_validator(
        "preflight_passed", "tests_passed", "quality_gate_passed", check_fields=False
    )
    @classmethod
    def require_pass(cls, value: bool) -> bool:
        if not value:
            raise ValueError("A failing check cannot certify completion")
        return value


class _Selection(_Evidence):
    selected_step: _Text


class _Implementation(_Evidence):
    step_fully_complete: StrictBool
    files_changed: list[_Text] = Field(strict=True)

    def outcome(self) -> PhaseStatus:
        # AI: a successful subtask can still leave the code loop unfinished.
        return (
            PhaseStatus.COMPLETED if self.step_fully_complete else PhaseStatus.RUNNING
        )


class _ReviewOutcome(StrEnum):
    CLEAN = "no_gaps"
    REOPEN = "gaps_found"


class _Review(_Evidence):
    review_outcome: _ReviewOutcome
    gaps: list[_Text] = Field(default_factory=list, strict=True)

    def outcome(self) -> PhaseStatus:
        if bool(self.gaps) != (self.review_outcome is _ReviewOutcome.REOPEN):
            raise ValueError("review_outcome and gaps disagree")
        return PhaseStatus.FAILED if self.gaps else PhaseStatus.COMPLETED


class _RoadmapAction(StrEnum):
    REMOVED = "removed"
    KEPT = "kept"


class _Finalize(_Evidence):
    memory_bank_updated: StrictBool
    roadmap_entry: _RoadmapAction

    def outcome(self) -> PhaseStatus:
        if self.roadmap_entry is _RoadmapAction.KEPT:
            return PhaseStatus.RUNNING
        if not self.memory_bank_updated:
            raise ValueError("Removed roadmap entry requires a memory bank update")
        return PhaseStatus.COMPLETED


class _Verify(_Evidence):
    roadmap_check: _Text
    progress_check: _Text

    @field_validator("roadmap_check", "progress_check")
    @classmethod
    def verify_check(cls, value: str) -> str:
        if phase_outcome(value) is not PhaseStatus.COMPLETED:
            raise ValueError("Verification must pass")
        return value


class _Fix(_Evidence):
    quality_passed: StrictBool
    tests_passed: StrictBool
    docs_passed: StrictBool

    @field_validator("quality_passed", "docs_passed")
    @classmethod
    def fix_check(cls, value: bool) -> bool:
        return _ChecksSummary.require_pass(value)


class _Checkpoint(_Evidence):
    snapshot_ref: _Text


class _Checks(_Evidence):
    preflight_passed: StrictBool


class _Docs(_Evidence):
    docs_phase_passed: StrictBool
    roadmap_sync_warning: StrictBool = False
    timestamps_valid: StrictBool = False

    def outcome(self) -> PhaseStatus:
        # AI: the commit prompt permits a roadmap-only warning after verified timestamps.
        if not self.docs_phase_passed and not (
            self.roadmap_sync_warning and self.timestamps_valid
        ):
            raise ValueError("Docs gate failed")
        return PhaseStatus.COMPLETED


class _Candidate(_Evidence):
    candidate_tree: _Text


class _Validation(_Evidence):
    timestamps_valid: StrictBool
    roadmap_sync_valid: StrictBool

    @field_validator("timestamps_valid", "roadmap_sync_valid")
    @classmethod
    def validation_check(cls, value: bool) -> bool:
        return _ChecksSummary.require_pass(value)


class _FinalGate(_Evidence):
    skipped_checks: list[_Text] = Field(strict=True)


type _Count = Annotated[int, Field(strict=True, ge=0)]
type _Ratio = Annotated[float, Field(strict=True, ge=0, le=1, allow_inf_nan=False)]


class _Scope(StrEnum):
    SOURCE = "source_changed"
    MARKDOWN = "markdown_only"
    MIXED = "mixed"


class _Target(StrEnum):
    COVERAGE = "coverage"
    QUALITY = "quality"
    TESTS = "tests"
    DOCS = "docs"


class _Diagnosis(_Evidence):
    change_scope: _Scope
    targets: list[_Target]
    mcp_available: StrictBool

    def outcome(self) -> PhaseStatus:
        return PhaseStatus.COMPLETED if self.mcp_available else PhaseStatus.FAILED


class _Coverage(_Evidence):
    final_coverage: _Ratio
    tests_added: (
        Annotated[int, Field(strict=True, gt=0)]
        | Annotated[list[_Text], Field(min_length=1)]
    )


class _Tests(_Evidence):
    pass_rate: _Ratio

    def outcome(self) -> PhaseStatus:
        if self.pass_rate != 1:
            raise ValueError("A passing test report requires a full pass rate")
        return PhaseStatus.COMPLETED


class _ContextAnalysis(_Evidence):
    sessions_analyzed: _Count
    calls_analyzed: _Count


class _SessionAnalysis(_Evidence):
    patterns_found: _Count
    recommendations: _Count


class _ToolsAnalysis(_Evidence):
    registered_count: _Count
    budget_ok: StrictBool
    reduction_potential: _Count


class _Compaction(_Evidence):
    report_path: _Text
    plan_created: StrictBool
    rule_created: StrictBool
    skill_updated: StrictBool


class _Issues(_Evidence):
    issues_found: _Count


class _StaticAnalysis(_Issues):
    gate_passed: StrictBool


class _Bugs(_Evidence):
    bugs_found: _Count


class _Performance(_Evidence):
    report_path: _Text
    total_issues: _Count
    overall_score: float = Field(strict=True, ge=0, allow_inf_nan=False)


class _FixTask(BaseModel):
    model_config = ConfigDict(extra="allow", hide_input_in_errors=True)
    scope: _Scope


class _CoverageTask(_FixTask):
    coverage: _Ratio | None
    coverage_threshold: _Ratio
    coverage_gaps: list[CoverageGap]


class _CodeTask(BaseModel):
    model_config = ConfigDict(extra="allow", hide_input_in_errors=True)
    selected_step: _Text
    plan_file: _Text | None = None
    scope: _Text | None = None
    roadmap_section: _Text | None = None
    partial_progress: str | None = None


class _GateOptions(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True, hide_input_in_errors=True)
    force_fresh: bool = False
    test_timeout: int | None = Field(default=None, gt=0)
    test_filter: _Text | None = None
    coverage_threshold: float | None = Field(default=None, ge=0, le=1)
    reflection: bool = False
    force_reflection: bool = False


RESULT_MODELS: dict[str, dict[str, type[_Evidence]]] = {
    "implement": {
        "select": _Selection,
        "code": _Implementation,
        "review": _Review,
        "finalize": _Finalize,
        "verify": _Verify,
        "fix": _Fix,
    },
    "commit": {
        "preflight": _Checkpoint,
        "checks": _Checks,
        "docs": _Docs,
        "candidate": _Candidate,
        "validate": _Validation,
        "final-gate": _FinalGate,
        "verify": _Verify,
    },
    "fix": {
        "diagnosis": _Diagnosis,
        "quality": _Checks,
        "coverage": _Coverage,
        "tests": _Tests,
        "docs": _Docs,
    },
    "analyze": {
        "context": _ContextAnalysis,
        "session": _SessionAnalysis,
        "tools": _ToolsAnalysis,
        "compact": _Compaction,
    },
    "review": {
        "review": _Review,
        "static-analysis": _StaticAnalysis,
        "bugs": _Bugs,
        "consistency": _Issues,
        "completeness": _Issues,
        "performance": _Performance,
    },
}
_TASK_MODELS: dict[tuple[str, str], type[BaseModel]] = {
    ("implement", "code"): _CodeTask,
    ("commit", "checks"): _GateOptions,
    ("fix", "coverage"): _CoverageTask,
    ("fix", "quality"): _FixTask,
    ("fix", "tests"): _FixTask,
    ("fix", "docs"): _FixTask,
}


def _model(pipeline: str, phase: str) -> type[_Evidence]:
    try:
        return RESULT_MODELS[pipeline][phase]
    except KeyError as exc:
        raise ValueError(f"No phase result contract for {pipeline}/{phase}") from exc


def validate_task(pipeline: str, phase: str, fields: dict[str, object]) -> None:
    """Check task inputs independently of outcome and publication validation."""
    model = _TASK_MODELS.get((pipeline, phase))
    if model is not None:
        _ = model.model_validate(fields)


def _deferred_outcomes(pipeline: str, phase: str) -> list[str]:
    if pipeline == "fix" and phase == "coverage":
        return ["skipped"]
    if pipeline == "fix" and phase == "tests":
        return ["redirect", "skipped"]
    return []


def validate_result(
    pipeline: str, phase: str, fields: dict[str, object]
) -> PhaseStatus:
    """Validate before writing any history, result bytes or experience event."""
    model = _model(pipeline, phase)
    if {"phase_status", "completed_at", "phase"} & fields.keys():
        raise ValueError("Phase identity and lifecycle metadata are reserved")
    # AI: Fix records skipped or redirected work without certifying completion.
    raw = fields.get("status")
    if isinstance(raw, str) and raw in DECISION_STATES:
        raise ValueError("Use the decision operation for workflow transitions")
    if isinstance(raw, str) and raw.lower() in _deferred_outcomes(pipeline, phase):
        return PhaseStatus.PENDING
    status = phase_outcome(raw)
    if status is not PhaseStatus.COMPLETED:
        return status
    try:
        _ = _ChecksSummary.model_validate(fields)
        return model.model_validate(fields).outcome()
    except ValidationError as exc:
        raise ValueError(f"{pipeline}/{phase}: {exc}") from exc


def _required(model: type[BaseModel] | None) -> list[str]:
    if model is None:
        return []
    return [key for key, field in model.model_fields.items() if field.is_required()]


def phase_guidance(pipeline: str, phase: str) -> dict[str, object]:
    """Emit the same field names and outcome vocabulary consumed at publication."""
    model = _model(pipeline, phase)
    return {
        "status": "ok",
        "task_required": _required(_TASK_MODELS.get((pipeline, phase))),
        "success_required": _required(model),
        "success": sorted(SUCCESS_ALIASES),
        "failure": sorted(FAILURE_ALIASES),
        "running": PhaseStatus.RUNNING.value,
        "decision_only": sorted(DECISION_STATES),
        "deferred": _deferred_outcomes(pipeline, phase),
    }


# AI: fingerprint the models that validate publication, including shared checks.
def contract_models(
    pipeline: str, phase: str
) -> tuple[type[BaseModel], type[BaseModel] | None, type[BaseModel]]:
    """Expose the same result, task and shared validation models to clients."""
    return _model(pipeline, phase), _TASK_MODELS.get((pipeline, phase)), _ChecksSummary
