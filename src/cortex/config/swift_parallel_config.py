"""Project-owned SwiftPM test classification, scope and duration evidence."""

import re
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from cortex.core.path_resolver import CortexResourceType, get_cortex_path

_FILENAME = "swift_parallel.json"
_ID = re.compile(r"[A-Za-z_]\w*\.(?:(?:[^/\s]+/)+[^/\s]+|[^/\s]+\([^/\s]*\))")
_ENV = r"^[A-Z][A-Z0-9_]*$"
_CONFIG = ConfigDict(extra="forbid", frozen=True, strict=True, allow_inf_nan=False)


def is_swift_test_id(value: str) -> bool:
    """Recognize both suite methods and top-level Swift Testing functions."""
    return _ID.fullmatch(value) is not None


def _validate_test_ids(ids: set[str]) -> None:
    if any(not is_swift_test_id(case) for case in ids):
        raise ValueError("Expected exact SwiftPM test IDs")


def _validate_durations(values: dict[str, float]) -> dict[str, float]:
    _validate_test_ids(set(values))
    if any(not 0 <= seconds <= 86400 for seconds in values.values()):
        raise ValueError("Expected measured SwiftPM durations in seconds")
    return values


class SwiftTestIsolation(StrEnum):
    """Only cases with reviewed worker-local resources may overlap."""

    WORKER_LOCAL = "worker-local"
    EXCLUSIVE = "exclusive"
    UNVERIFIED = "unverified"


class SwiftTimingGroup(BaseModel):
    """A TradeWing-owned review decision and timing sample for exact case IDs."""

    model_config = _CONFIG
    name: str = Field(min_length=1, max_length=100)
    isolation: SwiftTestIsolation
    seconds_by_test: dict[str, float] = Field(min_length=1, max_length=2000)

    @field_validator("seconds_by_test")
    @classmethod
    def validate_seconds(cls, values: dict[str, float]) -> dict[str, float]:
        return _validate_durations(values)


class SwiftKnownSkip(BaseModel):
    """An expected skip, optionally while a test's enable flag differs."""

    model_config = _CONFIG
    test_ids: tuple[str, ...] = Field(min_length=1, max_length=2000)
    required_environment: str | None = Field(default=None, pattern=_ENV)
    required_value: str | None = None

    @model_validator(mode="after")
    def validate_condition(self) -> "SwiftKnownSkip":
        _validate_test_ids(set(self.test_ids))
        if len(set(self.test_ids)) != len(self.test_ids):
            raise ValueError("A known skip lists the same test more than once")
        if self.required_environment is None and self.required_value is not None:
            raise ValueError("A required value needs an environment name")
        return self

    def expected(self, environment: Mapping[str, str]) -> bool:
        """Match absence, or the inverse of a reviewed enable flag."""
        if self.required_environment is None:
            return True
        observed = environment.get(self.required_environment)
        return observed is None or (
            self.required_value is not None and observed != self.required_value
        )


class SwiftProtectedRunConfig(BaseModel):
    """Project-specific data and credential inputs for a native test launch."""

    model_config = _CONFIG
    data_environment: str = Field(pattern=_ENV)
    settings_environment: str = Field(pattern=_ENV)
    blocked_paths: tuple[str, ...] = Field(min_length=1, max_length=50)
    read_only_paths: tuple[str, ...] = Field(default=(), max_length=50)
    python: str | None = Field(default=None, pattern=r"^python3\.[0-9]+$")

    @model_validator(mode="after")
    def validate_environment_names(self) -> "SwiftProtectedRunConfig":
        if self.data_environment == self.settings_environment:
            raise ValueError("Data and settings need different environment variables")
        return self


class SwiftParallelConfig(BaseModel):
    """Conservative project policy for SwiftPM partitioning and verification."""

    model_config = _CONFIG
    schema_version: int = Field(default=1, ge=1, le=1)
    workers: int = Field(default=3, ge=2, le=8)
    # AI: Retain the earlier opt-in list as a worker-local group for existing projects.
    seconds_by_test: dict[str, float] = Field(default_factory=dict, max_length=2000)
    groups: tuple[SwiftTimingGroup, ...] = Field(default=(), max_length=100)
    parameter_counts: dict[str, int] = Field(default_factory=dict, max_length=5000)
    known_skips: tuple[SwiftKnownSkip, ...] = Field(default=(), max_length=100)
    known_issues: dict[str, int] | None = Field(default=None, max_length=2000)
    protected_run: SwiftProtectedRunConfig | None = None
    atomic_coverage: bool = False

    @model_validator(mode="after")
    def validate_policy(self) -> "SwiftParallelConfig":
        _ = _validate_durations(self.seconds_by_test)
        _validate_test_ids(set(self.parameter_counts))
        if any(not 1 <= count <= 100000 for count in self.parameter_counts.values()):
            raise ValueError("Expected positive Swift Testing parameter counts")
        known = self.known_issues or {}
        _validate_test_ids(set(known))
        if any(not 1 <= count <= 100000 for count in known.values()):
            raise ValueError("Expected positive Swift Testing known issue counts")
        cases = [
            *self.seconds_by_test,
            *(case for group in self.groups for case in group.seconds_by_test),
        ]
        if not cases or len(cases) != len(set(cases)):
            raise ValueError("Assign each reviewed Swift test to only one group")
        skip_ids = [case for rule in self.known_skips for case in rule.test_ids]
        if len(skip_ids) != len(set(skip_ids)):
            raise ValueError("Assign each known Swift skip to only one rule")
        return self

    def isolated_durations(self) -> dict[str, float]:
        """Schedule only positive reviews. Unlisted tests remain exclusive."""
        samples = dict(self.seconds_by_test)
        for group in self.groups:
            if group.isolation is SwiftTestIsolation.WORKER_LOCAL:
                samples.update(group.seconds_by_test)
        return samples

    def reviewed_ids(self) -> set[str]:
        """Return every identifier used by the checked-in project policy."""
        return {
            *self.seconds_by_test,
            *self.parameter_counts,
            *(self.known_issues or {}),
            *(case for group in self.groups for case in group.seconds_by_test),
            *(case for rule in self.known_skips for case in rule.test_ids),
        }

    def expected_skips(
        self, expected: frozenset[str], environment: Mapping[str, str]
    ) -> frozenset[str]:
        """Derive the exact expected skips from the unchanged worker environment."""
        return expected.intersection(
            case
            for rule in self.known_skips
            if rule.expected(environment)
            for case in rule.test_ids
        )


def load_swift_parallel_config(root: Path) -> SwiftParallelConfig | None:
    """Read the project-owned opt-in policy through the existing config path."""
    root = root.resolve()
    path = get_cortex_path(root, CortexResourceType.CONFIG) / _FILENAME
    if not path.exists() and not path.is_symlink():
        return None
    if path.resolve() != path or not path.is_file():
        raise ValueError("SwiftPM parallel policy must be a local file")
    if path.stat().st_size > 512 * 1024:
        raise ValueError("SwiftPM parallel policy is too large")
    return SwiftParallelConfig.model_validate_json(path.read_bytes())
