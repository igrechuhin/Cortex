"""Verify stable case outcomes from Swift Testing's native event stream."""

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import BaseModel, Field, StrictBool

from cortex.config.swift_parallel_config import is_swift_test_id

SWIFT_EVENT_STREAM_VERSION = "6.4.0"

_SOURCE_LOCATION = re.compile(r"/[^/\r\n]+:\d+:\d+$")
_PARAMETER_LIFECYCLE = frozenset(
    ("testCaseStarted", "testCaseEnded", "testCaseSkipped")
)


class _Issue(BaseModel):
    is_known: bool = Field(alias="isKnown")


class _Message(BaseModel):
    symbol: str
    text: str = ""


class _SourceLocation(BaseModel):
    file_path: str | None = Field(default=None, alias="filePath")


class _Event(BaseModel):
    kind: str
    test_id: str | None = Field(default=None, alias="testID")
    declaration_id: str | None = Field(default=None, alias="id")
    is_parameterized: StrictBool | None = Field(default=None, alias="isParameterized")
    instant: dict[str, float] | None = None
    issue: _Issue | None = None
    messages: tuple[_Message, ...] = ()
    source: _SourceLocation | None = Field(default=None, alias="sourceLocation")


class _Record(BaseModel):
    kind: str
    payload: _Event
    version: str | None = None


class SwiftNativeCases(BaseModel):
    """Executed IDs and recorded skips, known issues, and body intervals."""

    passed: frozenset[str]
    skipped: frozenset[str]
    known_issues: dict[str, int]
    intervals: dict[str, tuple[float, float]]
    completed_parameters: dict[str, int] = Field(default_factory=dict)


def _case_identifier(identifier: str | None) -> str | None:
    if identifier is None:
        return None
    case = _SOURCE_LOCATION.sub("", identifier)
    # AI: Native Swift Testing functions end in parentheses. Nested suite IDs
    # can include slashes too, so the path shape alone does not identify a case.
    return case if case.endswith(")") and is_swift_test_id(case) else None


class SwiftPartitionEvidenceError(ValueError):
    """Test processes exited green, but native execution evidence is incomplete."""


@dataclass(frozen=True)
class SwiftNativeExpectations:
    """Reviewed input-dependent Swift Testing outcomes for this invocation."""

    parameter_counts: dict[str, int] = field(default_factory=dict[str, int])
    skipped: frozenset[str] = field(default_factory=frozenset[str])


@dataclass
class _ParameterEvents:
    declared: dict[str, bool] = field(default_factory=dict[str, bool])
    started: Counter[str] = field(default_factory=Counter[str])
    completed: Counter[str] = field(default_factory=Counter[str])
    reported: dict[str, int] = field(default_factory=dict[str, int])

    def record_declaration(self, event: _Event) -> None:
        if event.kind != "function":
            return
        identifier = _case_identifier(event.declaration_id)
        if identifier is None or event.is_parameterized is None:
            raise ValueError("Swift Testing did not identify a test declaration")
        if identifier in self.declared:
            raise ValueError(f"Swift Testing declared {identifier} twice")
        self.declared[identifier] = event.is_parameterized

    def record(self, event: _Event, identifier: str, active: bool) -> None:
        if event.kind == "testCaseStarted":
            if not active:
                raise ValueError(
                    f"Swift Testing started a parameter outside {identifier}"
                )
            self.started[identifier] += 1
        elif event.kind == "testCaseEnded":
            if not active or self.completed[identifier] >= self.started[identifier]:
                raise ValueError(
                    f"Swift Testing ended a parameter without a start in {identifier}"
                )
            self.completed[identifier] += 1
        elif event.kind == "testCaseSkipped":
            raise ValueError(f"Swift Testing skipped a parameter of {identifier}")
        elif event.kind == "testEnded":
            for message in event.messages:
                match = _PARAMETER_SUMMARY.search(message.text)
                if match:
                    if identifier in self.reported:
                        raise ValueError(
                            f"Swift Testing repeated the case total for {identifier}"
                        )
                    self.reported[identifier] = int(match["count"])

    def verify(
        self, passed: frozenset[str], expected_counts: dict[str, int]
    ) -> dict[str, int]:
        if not passed <= self.declared.keys():
            raise ValueError("Swift Testing executed an undeclared test function")
        parameterized = {name for name in passed if self.declared[name]}
        if (
            self.started != self.completed
            or parameterized != self.started.keys()
            or parameterized != self.reported.keys()
        ):
            raise ValueError("Swift Testing parameter events are incomplete")
        for identifier in parameterized:
            observed = self.completed[identifier]
            if observed != self.reported[identifier] or observed != expected_counts.get(
                identifier
            ):
                raise ValueError(
                    f"Swift Testing parameter total is unproven for {identifier}: "
                    + f"{observed} completed, {self.reported[identifier]} reported, "
                    + f"{expected_counts.get(identifier)} expected"
                )
        if (passed & expected_counts.keys()) - parameterized:
            raise ValueError(
                "A reviewed Swift Testing parameterized function lost its cases"
            )
        return dict(self.completed)


_PARAMETER_SUMMARY = re.compile(
    r" with (?P<count>[1-9][0-9]*) test cases? passed after "
)


@dataclass
class _RunEvents:
    starts: dict[str, float] = field(default_factory=dict[str, float])
    intervals: dict[str, tuple[float, float]] = field(
        default_factory=dict[str, tuple[float, float]]
    )
    skipped: set[str] = field(default_factory=set[str])
    skipped_suites: set[str] = field(default_factory=set[str])
    known: Counter[str] = field(default_factory=Counter[str])
    runs: Counter[str] = field(default_factory=Counter[str])
    parameters: _ParameterEvents = field(default_factory=_ParameterEvents)

    def record(self, record: _Record, expected: frozenset[str]) -> None:
        event = record.payload
        if record.kind == "test":
            self.parameters.record_declaration(event)
        if record.kind != "event":
            return
        identifier = _case_identifier(event.test_id)
        if event.kind in _PARAMETER_LIFECYCLE and identifier not in expected:
            raise ValueError(
                "Swift Testing parameter event has no selected test function"
            )
        if event.kind in ("runStarted", "runEnded"):
            self.runs[event.kind] += 1
        if event.kind == "issueRecorded":
            if (
                event.issue is None
                or not event.issue.is_known
                or identifier not in expected
            ):
                raise ValueError("Swift Testing recorded an unexpected issue")
            assert identifier is not None
            self.known[identifier] += 1
        if identifier is not None:
            self.parameters.record(
                event,
                identifier,
                identifier in self.starts and identifier not in self.intervals,
            )
            _record_case(event, identifier, self.starts, self.intervals, self.skipped)
        elif event.kind == "testSkipped" and event.test_id:
            self.skipped_suites.add(event.test_id)

    def expanded_skips(self, expected: frozenset[str]) -> frozenset[str]:
        skipped = set(self.skipped)
        for suite in self.skipped_suites:
            cases = {
                case for case in expected if case.startswith((f"{suite}/", f"{suite}."))
            }
            if not cases:
                raise ValueError(f"Swift Testing skipped an unexpected suite: {suite}")
            skipped.update(cases)
        return frozenset(skipped)


@dataclass(frozen=True)
class SwiftNativeInventory:
    """Native case IDs, parameter flags, and compiler-reported source paths."""

    ids: frozenset[str]
    parameterized: frozenset[str]
    sources: dict[str, str]


def read_swift_discovery(path: Path, expected: frozenset[str]) -> SwiftNativeInventory:
    """Read exact declaration metadata produced by Swift Testing list mode."""
    declarations = _ParameterEvents()
    sources: dict[str, str] = {}
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            record = _Record.model_validate_json(line)
            if (
                record.version != SWIFT_EVENT_STREAM_VERSION
                or record.kind != "test"
                or record.payload.kind not in ("suite", "function")
            ):
                raise ValueError("Unsupported Swift Testing discovery record")
            declarations.record_declaration(record.payload)
            _record_source(record.payload, sources)
    actual = frozenset(declarations.declared)
    if expected != actual:
        missing = ", ".join(sorted(expected - actual))
        unexpected = ", ".join(sorted(actual - expected))
        raise ValueError(
            "Swift Testing declarations differ from native test IDs; "
            + f"missing: {missing or 'none'}; unexpected: {unexpected or 'none'}"
        )
    parameterized = frozenset(
        case for case, has_cases in declarations.declared.items() if has_cases
    )
    return SwiftNativeInventory(actual, parameterized, sources)


def _record_source(declaration: _Event, sources: dict[str, str]) -> None:
    location = declaration.source
    if declaration.kind == "function" and location is not None and location.file_path:
        if (case := _case_identifier(declaration.declaration_id)) is not None:
            sources[case] = location.file_path


def verify_swift_events(
    path: Path, expected: frozenset[str], outcomes: SwiftNativeExpectations
) -> SwiftNativeCases:
    """Check all declared tests, including each parameter lifecycle and known skips."""
    run = _RunEvents()
    with path.open(encoding="utf-8") as stream:
        for line in stream:
            run.record(_Record.model_validate_json(line), expected)
    if (
        run.runs != {"runStarted": 1, "runEnded": 1}
        or run.starts.keys() != run.intervals.keys()
    ):
        raise ValueError("Swift Testing event stream is incomplete")
    passed = frozenset(run.intervals)
    skipped = run.expanded_skips(expected)
    if expected != passed | skipped or passed & skipped:
        raise ValueError("Swift Testing executed a different case inventory")
    if skipped != outcomes.skipped:
        raise ValueError("Swift Testing skips differ from the reviewed skip policy")
    return SwiftNativeCases(
        passed=passed,
        skipped=skipped,
        known_issues=dict(run.known),
        intervals=run.intervals,
        completed_parameters=run.parameters.verify(passed, outcomes.parameter_counts),
    )


def _record_case(
    event: _Event,
    identifier: str,
    starts: dict[str, float],
    intervals: dict[str, tuple[float, float]],
    skipped: set[str],
) -> None:
    if event.kind == "testSkipped":
        if identifier in skipped:
            raise ValueError(f"Swift Testing skipped {identifier} more than once")
        skipped.add(identifier)
        return
    if event.kind not in ("testStarted", "testEnded"):
        return
    if event.instant is None or "absolute" not in event.instant:
        raise ValueError("Swift Testing event has no monotonic timestamp")
    moment = event.instant["absolute"]
    if event.kind == "testStarted" and identifier not in starts:
        starts[identifier] = moment
    elif (
        event.kind == "testEnded"
        and identifier in starts
        and identifier not in intervals
    ):
        _require_passing_case(event, identifier, moment >= starts[identifier])
        intervals[identifier] = (starts[identifier], moment)
    else:
        raise ValueError(
            f"Swift Testing reported a duplicate or unordered event for {identifier}"
        )


def _require_passing_case(event: _Event, identifier: str, ordered: bool) -> None:
    if not ordered or not any(
        message.symbol in ("pass", "passWithKnownIssue") for message in event.messages
    ):
        raise ValueError(
            f"Swift Testing did not report a passing outcome for {identifier}"
        )


def swift_native_failure_counts(
    path: Path, expected: frozenset[str]
) -> tuple[int, int]:
    """Recover exact reported test failures from an otherwise failed process."""
    passed: set[str] = set()
    failed: set[str] = set()
    try:
        with path.open(encoding="utf-8") as stream:
            for line in stream:
                event = _Record.model_validate_json(line).payload
                identifier = _case_identifier(event.test_id)
                if (
                    event.kind != "testEnded"
                    or identifier is None
                    or identifier not in expected
                ):
                    continue
                symbols = {message.symbol for message in event.messages}
                if "fail" in symbols:
                    failed.add(identifier)
                elif symbols & {"pass", "passWithKnownIssue"}:
                    passed.add(identifier)
    except (OSError, ValueError):
        # AI: A malformed failure transcript cannot certify counts or a pass.
        return 0, 0
    return len(passed - failed), len(failed)


def record_swift_partition_outcomes(
    path: Path, ids: frozenset[str], cases: tuple[SwiftNativeCases, ...]
) -> None:
    """Persist only outcomes which reconcile with the complete assigned inventory."""
    completed = [identifier for run in cases for identifier in run.passed | run.skipped]
    if len(completed) != len(ids) or frozenset(completed) != ids:
        raise SwiftPartitionEvidenceError(
            "SwiftPM partition did not complete its inventory"
        )
    _ = path.write_text(
        json.dumps([case.model_dump(mode="json") for case in cases], indent=2) + "\n"
    )
