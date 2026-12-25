"""Bounded findings for passive workflow readiness, independent of transport health."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field, computed_field


class Severity(StrEnum):
    CONFIRMED = "confirmed"
    WARNING = "warning"
    BLOCKED = "blocked"
    UNKNOWN = "unknown"


class Finding(BaseModel):
    """Only allowlisted labels and normalized local observations reach the client."""

    component: str = Field(max_length=64)
    observed: str | None = Field(max_length=128)
    expected: str | None = Field(max_length=128)
    evidence: str = Field(max_length=96)
    severity: Severity
    remediation: str | None = Field(default=None, max_length=160)

    @computed_field
    @property
    def text(self) -> str:
        line = f"{self.component} [{self.severity}] {self.observed or 'unknown'}"
        if self.expected and self.expected != self.observed:
            line += f" (expected {self.expected})"
        line += f" via {self.evidence}"
        return line if not self.remediation else f"{line}. {self.remediation}"


def compare(
    component: str,
    observed: str | None,
    expected: str | None,
    evidence: str,
    remediation: str,
    mismatch: Severity = Severity.BLOCKED,
) -> Finding:
    if observed is None or expected is None:
        severity = Severity.UNKNOWN
    elif observed == expected:
        severity = Severity.CONFIRMED
    else:
        severity = mismatch
    return Finding(
        component=component,
        observed=observed,
        expected=expected,
        evidence=evidence,
        severity=severity,
        remediation=None if severity is Severity.CONFIRMED else remediation,
    )


class Readiness(BaseModel):
    findings: list[Finding] = Field(max_length=32)

    @computed_field
    @property
    def status(self) -> Severity:
        levels = {item.severity for item in self.findings}
        for severity in (Severity.BLOCKED, Severity.WARNING, Severity.UNKNOWN):
            if severity in levels:
                return severity
        return Severity.CONFIRMED

    @computed_field
    @property
    def text(self) -> str:
        heading = f"Workflow readiness [{self.status}]. No checks ran."
        return "\n".join([heading, *(item.text for item in self.findings)])
