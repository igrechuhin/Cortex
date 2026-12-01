"""Test acceptance row structure, baseline, and criterion-specific outcomes."""

import pytest

from cortex.core.plan_acceptance import (
    acceptance_error,
    add_acceptance_definitions,
    initialize_plan_acceptance,
    seal_new_acceptance_definitions,
    validate_acceptance_preservation,
)

_COVERAGE = (
    "- [required] coverage | Reach coverage goal | Read coverage report | >= 95%"
)


def _plan(criteria: str, status: str = "PENDING") -> str:
    return f"---\nstatus: {status}\n---\n\n## Success Criteria\n\n{criteria}\n"


@pytest.mark.parametrize(
    "criteria",
    [
        "",
        "- [recommended] tests | Cover tests | Run suite | Passed",
        "- [required] coverage | Reach coverage goal | TBD | >= 95%",
        "- [required] coverage | Reach coverage goal | Read report | >= ninety",
        f"{_COVERAGE}\n{_COVERAGE}",
        f"~~~text\n{_COVERAGE}\n~~~",
        f"{_COVERAGE}\n\n## Verification\n\n{_COVERAGE}",
    ],
)
def test_pending_plan_with_incomplete_criteria_cannot_be_ready(criteria: str) -> None:
    content = initialize_plan_acceptance(_plan(criteria))

    assert acceptance_error(content)
    with pytest.raises(ValueError):
        _ = initialize_plan_acceptance(_plan(criteria, "READY"))


@pytest.mark.parametrize(
    ("suffix", "detail"),
    [
        ("", "passing outcome"),
        (" | fail | 95% | [report](report.md)", "passing outcome"),
        (" | pass | 95% | report.md", "evidence link"),
        (" | pass | 95 | [report](report.md)", "expected unit"),
        (" | pass | 94.4% | [report](report.md)", "does not meet >= 95%"),
        (" | pass | 95% | [report](report.md)", None),
    ],
)
def test_required_numeric_threshold_has_independent_result(
    suffix: str, detail: str | None
) -> None:
    content = initialize_plan_acceptance(_plan(_COVERAGE)) + "\n"
    content = content.replace(_COVERAGE, _COVERAGE + suffix)

    assert acceptance_error(content) is None
    error = acceptance_error(content, complete=True)
    if detail is None:
        assert error is None
    else:
        assert error is not None and detail in error


def test_recommendation_needs_no_result_for_completion() -> None:
    recommendation = "- [recommended] focus | Improve coverage | Read report | >= 99%"
    content = initialize_plan_acceptance(
        _plan(f"{_COVERAGE} | pass | 95% | [report](report.md)\n{recommendation}")
    )

    assert acceptance_error(content, complete=True) is None


def test_sealed_definition_cannot_be_weakened() -> None:
    content = initialize_plan_acceptance(_plan(_COVERAGE))
    weaker = content.replace(">= 95%", ">= 90%")

    assert (
        acceptance_error(weaker)
        == "Acceptance definitions differ from the sealed baseline"
    )
    assert acceptance_error(content.replace("acceptance: 1\n", ""))
    assert acceptance_error(
        content.replace("acceptance: 1\n", "acceptance: 1\nacceptance: 1\n")
    )


def test_legacy_plan_has_no_acceptance_requirement() -> None:
    assert acceptance_error(_plan("", "DONE"), complete=True) is None
    with pytest.raises(ValueError, match="terminal status"):
        _ = initialize_plan_acceptance(_plan(_COVERAGE, "DONE"))


def test_unsealed_draft_corrections_preserve_changed_definition_and_reason() -> None:
    draft = initialize_plan_acceptance(_plan("- [required] coverage | draft wording"))

    revised = add_acceptance_definitions(
        draft, [_COVERAGE], "Complete the coverage check", replace_draft=True
    )

    assert acceptance_error(revised) is None
    assert "- [required] coverage | draft wording" in revised
    assert "**Reason**\n\nComplete the coverage check" in revised


def test_sealed_criteria_can_only_be_augmented() -> None:
    content = initialize_plan_acceptance(_plan(_COVERAGE))
    addition = "- [required] runtime | Validate CLI | Run smoke test | Exit zero"

    revised = add_acceptance_definitions(content, [addition], "Cover CLI integration")

    assert acceptance_error(revised) is None
    assert _COVERAGE in revised
    assert revised.count(addition) == 2
    assert "**Reason**\n\nCover CLI integration" in revised
    with pytest.raises(ValueError, match="Only unsealed"):
        _ = add_acceptance_definitions(
            content, [addition], "Replace", replace_draft=True
        )
    with pytest.raises(ValueError, match="rewrite plan change history"):
        validate_acceptance_preservation(
            revised, revised.replace("Cover CLI integration", "")
        )


def test_missing_baseline_cannot_be_sealed_again() -> None:
    content = initialize_plan_acceptance(_plan(_COVERAGE))
    edited = "\n".join(
        line
        for line in content.splitlines()
        if not line.startswith("acceptance_baseline:")
    ).replace(">= 95%", ">= 90%")

    assert seal_new_acceptance_definitions(edited) == edited
    assert acceptance_error(edited)
