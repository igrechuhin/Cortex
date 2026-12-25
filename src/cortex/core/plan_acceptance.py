"""Versioned acceptance definitions and evidence attached to a Cortex plan."""

import hashlib
import json
import re
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from decimal import Decimal
from operator import eq, ge, gt, le, lt

from pydantic import BaseModel, ConfigDict

from cortex.core.models._enums import PlanStatus
from cortex.core.plan_change_history import (
    CHANGE_HISTORY_HEADING,
    append_change_history_entry,
    extract_markdown_section,
)
from cortex.core.plan_metadata import (
    first_frontmatter_block,
    read_frontmatter_fields,
    read_plan_status_metadata,
)

_VERSION_FIELD = "acceptance"
_BASELINE_FIELD = "acceptance_baseline"
_BASELINE_PENDING = "pending"
_VERSION = "1"
_HEADINGS = {"## Success Criteria", "## Verification"}
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_ROW_MARKER = re.compile(r"^\s*[-*+]\s+\[(?:required|recommended)\b", re.I)
_ROW_LEAD = re.compile(r"^- \[(required|recommended)\] ([a-z][a-z0-9-]*)$")
_LINK = re.compile(r"\[[^\[\]\r\n]+\]\((?:<[^<>\r\n]+>|[^()\s<>]+)\)")
_NUMBER = r"(-?[0-9]+(?:\.[0-9]+)?)[ \t]*(%?)"
_THRESHOLD = re.compile(r"(>=|<=|==|>|<)[ \t]*" + _NUMBER)
_COMPARISONS: dict[str, Callable[[Decimal, Decimal], bool]] = {
    ">=": ge,
    "<=": le,
    "==": eq,
    ">": gt,
    "<": lt,
}
_PLACEHOLDERS = {"", "tbd", "todo", "n/a", "none", "-", "…", "..."}


class AcceptanceCriterion(BaseModel):
    """A requirement and check, optionally accompanied by its observed result."""

    model_config = ConfigDict(frozen=True)

    criterion_id: str
    required: bool
    requirement: str
    method: str
    expected: str
    outcome: str = ""
    actual: str = ""
    evidence: str = ""

    def definition(self) -> tuple[str, bool, str, str, str]:
        """Return the sealed fields, leaving result revisions independent."""
        return (
            self.criterion_id,
            self.required,
            self.requirement,
            self.method,
            self.expected,
        )


def uses_plan_acceptance(content: str) -> bool:
    """Identify the new contract even when one of its two fields is damaged."""
    return bool(
        read_frontmatter_fields(content, _VERSION_FIELD)
        or read_frontmatter_fields(content, _BASELINE_FIELD)
    )


def _unfenced_lines(lines: list[str], offset: int = 0) -> Iterator[tuple[int, str]]:
    fence = ""
    for index, line in enumerate(lines[offset:], start=offset):
        marker = _FENCE.match(line)
        if marker:
            delimiter = marker.group(1)
            if not fence:
                fence = delimiter
            elif delimiter.startswith(fence) and not line[marker.end() :].strip():
                fence = ""
            continue
        if not fence:
            yield index, line


def acceptance_section_bounds(content: str) -> tuple[int, int]:
    """Return the exact existing criteria section's body line range."""
    lines = content.splitlines()
    frontmatter = first_frontmatter_block(content)
    offset = 0 if frontmatter is None else 2 + len(frontmatter.splitlines())
    start, end = -1, len(lines)
    for index, line in _unfenced_lines(lines, offset):
        if not line.startswith("## "):
            continue
        if start != -1 and end == len(lines):
            end = index
        if line in _HEADINGS:
            if start != -1:
                raise ValueError("Use one acceptance criteria section")
            start = index + 1
    return start, end


def _defined(value: str) -> bool:
    return value.strip("`*_<> ").casefold() not in _PLACEHOLDERS


def parse_acceptance_row(line: str) -> AcceptanceCriterion:
    """Parse one compact Markdown definition, optionally with a result suffix."""
    fields = [part.strip() for part in line.split(" | ")]
    lead = _ROW_LEAD.fullmatch(fields[0])
    if lead is None or len(fields) not in {4, 7} or not all(map(_defined, fields[1:4])):
        raise ValueError(
            "Malformed acceptance row: provide ID, requirement, method and expected result"
        )
    required, criterion_id = lead.groups()
    requirement, method, expected = fields[1:4]
    if expected.startswith((">", "<", "=")) and not _THRESHOLD.fullmatch(expected):
        raise ValueError(
            f"Malformed numeric threshold for acceptance criterion '{criterion_id}'"
        )
    outcome, actual, evidence = fields[4:] if len(fields) == 7 else ("", "", "")
    return AcceptanceCriterion(
        criterion_id=criterion_id,
        required=required == "required",
        requirement=requirement,
        method=method,
        expected=expected,
        outcome=outcome,
        actual=actual,
        evidence=evidence,
    )


def _acceptance_row_lines(content: str) -> Iterator[tuple[int, str]]:
    start, end = acceptance_section_bounds(content)
    if start >= 0:
        for index, line in _unfenced_lines(content.splitlines()[:end], start):
            if _ROW_MARKER.match(line):
                yield index, line


def acceptance_rows(content: str) -> Iterator[tuple[int, AcceptanceCriterion]]:
    """Yield the line index and parsed criterion for unfenced acceptance rows."""
    for index, line in _acceptance_row_lines(content):
        yield index, parse_acceptance_row(line)


def acceptance_criteria(content: str) -> list[AcceptanceCriterion]:
    """Read unique criteria from the existing success or staged verification section."""
    criteria: dict[str, AcceptanceCriterion] = {}
    for _, criterion in acceptance_rows(content):
        if criterion.criterion_id in criteria:
            raise ValueError(
                f"Duplicate acceptance criterion '{criterion.criterion_id}'"
            )
        criteria[criterion.criterion_id] = criterion
    if not any(criterion.required for criterion in criteria.values()):
        raise ValueError(
            "At least one structured required acceptance criterion is needed"
        )
    return list(criteria.values())


def acceptance_definitions_digest(criteria: list[AcceptanceCriterion]) -> str:
    """Hash the exact definition fields independently of status and evidence."""
    definitions = sorted(criterion.definition() for criterion in criteria)
    payload = json.dumps(definitions, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _verified_definitions(content: str) -> list[AcceptanceCriterion]:
    if read_frontmatter_fields(content, _VERSION_FIELD) != [_VERSION]:
        raise ValueError(
            "Plan has a missing, duplicate or unsupported acceptance version"
        )
    criteria = acceptance_criteria(content)
    baselines = read_frontmatter_fields(content, _BASELINE_FIELD)
    if baselines == [_BASELINE_PENDING]:
        raise ValueError("Register the plan to seal its acceptance definitions")
    if baselines != [acceptance_definitions_digest(criteria)]:
        raise ValueError("Acceptance definitions differ from the sealed baseline")
    return criteria


def acceptance_error(content: str, *, complete: bool = False) -> str | None:
    """Return a lifecycle refusal for a versioned plan; accept legacy plans."""
    if not uses_plan_acceptance(content):
        return None
    try:
        criteria = _verified_definitions(content)
        if complete:
            for criterion in criteria:
                if criterion.required:
                    _verify_result(criterion)
    except ValueError as exc:
        return str(exc)
    return None


def _verify_result(criterion: AcceptanceCriterion) -> None:
    label = f"Acceptance criterion '{criterion.criterion_id}'"
    if criterion.outcome != "pass" or not _defined(criterion.actual):
        raise ValueError(f"{label} requires a passing outcome and actual result")
    if not _LINK.fullmatch(criterion.evidence):
        raise ValueError(f"{label} requires a Markdown evidence link")
    threshold = _THRESHOLD.fullmatch(criterion.expected)
    if threshold is None:
        return
    actual = re.fullmatch(_NUMBER, criterion.actual)
    op, expected_number, expected_unit = threshold.groups()
    if actual is None or actual.group(2) != expected_unit:
        raise ValueError(f"{label} requires a numeric result in the expected unit")
    if not _COMPARISONS[op](Decimal(actual.group(1)), Decimal(expected_number)):
        raise ValueError(
            f"{label}: {criterion.actual} does not meet {criterion.expected}"
        )


def _set_acceptance_field(content: str, field: str, value: str) -> str:
    lines = content.splitlines(keepends=True)
    frontmatter = first_frontmatter_block(content)
    if frontmatter is None:
        return f"---\n{field}: {value}\n---\n\n{content}"
    end = 1 + len(frontmatter.splitlines())
    line_pattern = re.compile(rf"^{re.escape(field)}[ \t]*:", re.I)
    retained = [line for line in lines[1:end] if not line_pattern.match(line)]
    newline = "\r\n" if lines[0].endswith("\r\n") else "\n"
    return "".join([lines[0], *retained, f"{field}: {value}{newline}", *lines[end:]])


def seal_new_acceptance_definitions(content: str) -> str:
    """Seal structurally valid new definitions without re-sealing prior edits."""
    if read_frontmatter_fields(content, _VERSION_FIELD) != [_VERSION]:
        return content
    if read_frontmatter_fields(content, _BASELINE_FIELD) != [_BASELINE_PENDING]:
        return content
    try:
        criteria = acceptance_criteria(content)
    except ValueError:
        return content
    return _set_acceptance_field(
        content, _BASELINE_FIELD, acceptance_definitions_digest(criteria)
    )


def add_acceptance_definitions(
    content: str, rows: list[str], reason: str, *, replace_draft: bool = False
) -> str:
    """Add prospective criteria with an attributable reason, preserving sealed rows."""
    if read_frontmatter_fields(content, _VERSION_FIELD) != [_VERSION]:
        raise ValueError("A versioned plan with one acceptance version is required")
    pending = read_frontmatter_fields(content, _BASELINE_FIELD) == [_BASELINE_PENDING]
    if replace_draft and not pending:
        raise ValueError("Only unsealed draft criteria can be replaced")
    if not pending:
        _ = _verified_definitions(content)
    if not _defined(reason) or len(reason.splitlines()) != 1:
        raise ValueError("An acceptance revision requires a single-line reason")
    for row in rows:
        if len(row.splitlines()) != 1 or len(row.split(" | ")) != 4:
            raise ValueError("Acceptance revisions add definition rows without results")
        _ = parse_acceptance_row(row)
    before = []
    if replace_draft:
        before = [line for _, line in _acceptance_row_lines(content)]
    prepared = _remove_draft_criteria(content) if replace_draft else content
    updated = _insert_acceptance_definitions(prepared, rows)
    sealed = _set_acceptance_field(
        updated,
        _BASELINE_FIELD,
        acceptance_definitions_digest(acceptance_criteria(updated)),
    )
    return _record_acceptance_revision(sealed, before, rows, reason)


def _record_acceptance_revision(
    content: str, before: list[str], added: list[str], reason: str
) -> str:
    timestamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    entry = [f"### {timestamp} — agent", ""]
    if before:
        entry.extend(["**Draft acceptance criteria replaced**", "", *before, ""])
    entry.extend(
        ["**Acceptance criteria added**", "", *added, "", "**Reason**", "", reason]
    )
    return append_change_history_entry(content, "\n".join(entry))


def _remove_draft_criteria(content: str) -> str:
    remove = {index for index, _ in _acceptance_row_lines(content)}
    return "".join(
        line
        for index, line in enumerate(content.splitlines(keepends=True))
        if index not in remove
    )


def _insert_acceptance_definitions(content: str, rows: list[str]) -> str:
    start, end = acceptance_section_bounds(content)
    new_rows = "\n".join(rows)
    if start < 0:
        return f"{content.rstrip()}\n\n## Success Criteria\n\n{new_rows}\n"
    lines = content.splitlines(keepends=True)
    body = "".join(lines[:end]).rstrip()
    return f"{body}\n\n{new_rows}\n\n" + "".join(lines[end:])


def validate_acceptance_preservation(before: str, after: str) -> None:
    """Keep managed text edits from bypassing definitions, history, or completion."""
    if not uses_plan_acceptance(before):
        return
    for field in (_VERSION_FIELD, _BASELINE_FIELD):
        original = read_frontmatter_fields(before, field)
        if original != read_frontmatter_fields(after, field):
            raise ValueError("Managed edit cannot change plan acceptance metadata")
    history = extract_markdown_section(before, CHANGE_HISTORY_HEADING)
    if history:
        updated_history = extract_markdown_section(after, CHANGE_HISTORY_HEADING) or ""
        if updated_history != history and not updated_history.startswith(
            f"{history}\n"
        ):
            raise ValueError("Managed edit cannot rewrite plan change history")
    terminal = read_plan_status_metadata(after).status == PlanStatus.DONE
    baseline = read_frontmatter_fields(before, _BASELINE_FIELD)
    if baseline == [_BASELINE_PENDING] and not terminal:
        original_rows = [line for _, line in _acceptance_row_lines(before)]
        if original_rows != [line for _, line in _acceptance_row_lines(after)]:
            raise ValueError("Use plan enrich for reasoned acceptance revisions")
        return
    if error := acceptance_error(after, complete=terminal):
        raise ValueError(error)


def initialize_plan_acceptance(content: str) -> str:
    """Opt a freshly published plan into the new contract before writing it."""
    metadata = read_plan_status_metadata(content)
    if metadata.conflicting or metadata.status in {
        PlanStatus.DONE,
        PlanStatus.CANCELLED,
    }:
        raise ValueError("New plans cannot publish a conflicting or terminal status")
    if not read_frontmatter_fields(content, "status"):
        status = metadata.raw_token or PlanStatus.PENDING.value
        content = _set_acceptance_field(content, "status", status)
    content = _set_acceptance_field(content, _VERSION_FIELD, _VERSION)
    provided = read_frontmatter_fields(content, _BASELINE_FIELD)
    if provided not in ([], [_BASELINE_PENDING]):
        raise ValueError("New plan content cannot provide an acceptance baseline")
    content = _set_acceptance_field(content, _BASELINE_FIELD, _BASELINE_PENDING)
    content = seal_new_acceptance_definitions(content)
    if metadata.status in {PlanStatus.READY, PlanStatus.IN_PROGRESS}:
        if error := acceptance_error(content):
            raise ValueError(error)
    return content
