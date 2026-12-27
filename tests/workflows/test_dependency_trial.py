"""Controlled comparisons for the optional test selection experiment."""

from pathlib import PurePosixPath

import pytest

from cortex.tools.execution.swift_test_impact import swift_test_fallback
from tests.workflows.dependency_trial import (
    Inputs,
    Observation,
    ObservationIndex,
    Outcome,
    Selection,
    changed_definitions,
    missed_failures,
)

_INPUTS = Inputs(
    architecture="arm64", toolchain="swift 6", environment="A", resources="B"
)
_CORE = "src/lib/core.py"
_SHARED = "src/lib/common.py"
_ONE = "tests/test_one.py::test_loaded"
_TWO = "tests/test_two.py::test_called"
_THREE = "tests/test_three.py::test_control"
_NEW = "tests/test_three.py::test_new"
_IDS = {_ONE, _TWO, _THREE}


def _index(extra: str = "") -> ObservationIndex:
    sources = {
        _CORE: "class Leaf: pass",
        _SHARED: "from .core import Leaf",
        "tests/test_one.py": "import lib.common",
        "tests/test_two.py": "pass",
        "tests/test_three.py": extra,
    }
    observed = {
        _ONE: frozenset({"tests/test_one.py@test_loaded"}),
        _TWO: frozenset({_CORE + "@Leaf.invoke"}),
        _THREE: frozenset[str](),
    }
    return ObservationIndex.build(sources, observed, _INPUTS)


def test_transitive_imports_and_observations_are_additive() -> None:
    changed = changed_definitions(
        "class Leaf: pass\ndef old(): pass\ndef unchanged(): pass",
        "class Leaf: x=1\nasync def other(): pass\ndef unchanged(): pass",
    )
    result = _index().predict({_CORE: changed}, _IDS, _INPUTS)

    assert changed == {"Leaf", "old", "other"}
    assert result.impacted == {_ONE, _TWO}
    assert result.probe == {_TWO} and result.expression == "test_two.py"
    assert "observed=1" in result.reasons
    assert not result.fallback


def test_empty_change_set() -> None:
    result = _index().predict({}, _IDS, _INPUTS)
    assert result.impacted == _IDS and "empty change set" in result.fallback


def test_new_test_included_and_removed_test_invalidates() -> None:
    index = _index()

    added = index.predict({_CORE: {"Leaf"}}, _IDS | {_NEW}, _INPUTS)
    removed = index.predict({_CORE: {"Leaf"}}, _IDS - {_TWO}, _INPUTS)

    assert _NEW in added.impacted and _NEW in added.probe
    assert removed.impacted == _IDS - {_TWO}
    assert "removed test" in removed.fallback


@pytest.mark.parametrize(
    "source",
    [
        "getattr(obj, dynamic)()",
        "importlib.import_module(module)",
        "from lib import *",
        "def run(cb): cb()",
        "from importlib import import_module as load; load(name)",
    ],
)
def test_unresolved_calls_never_exclude_tests(source: str) -> None:
    result = _index(source).predict({_CORE: {"Leaf"}}, _IDS, _INPUTS)
    assert result.impacted == _IDS and "unresolved dynamic calls" in result.fallback


@pytest.mark.parametrize(
    "paths",
    [
        ("resource.txt",),
        ("pytest.ini",),
        ("tests/conftest.py",),
        ("deleted.py",),
        (_CORE, "renamed.py"),
        ("generated.json",),
        (".ignored",),
        ("missing",),
    ],
)
def test_external_inputs_and_move_sides_force_full_scope(
    paths: tuple[str, ...],
) -> None:
    result = _index().predict(dict.fromkeys(paths, set()), _IDS, _INPUTS)
    assert result.impacted == _IDS and "unknown path or resource" in result.fallback
    if "tests/conftest.py" in paths:
        assert "shared fixture setup" in result.fallback


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("architecture", "x86_64"),
        ("toolchain", "swift 7"),
        ("environment", "changed"),
        ("resources", "new digest"),
    ],
)
def test_swift_identity_change_overrides_a_narrow_path(field: str, value: str) -> None:
    path = PurePosixPath("Sources/Library/File.swift")
    current = _INPUTS.model_copy(update={field: value})

    candidate = swift_test_fallback((path,))
    fallback = swift_test_fallback((path, PurePosixPath("Package.swift")))
    result = _index().predict({str(path): set()}, _IDS, current)

    assert candidate is None
    assert fallback and fallback.reason == "project-configuration-or-root-input"
    assert result.impacted == _IDS and f"{field} changed or missing" in result.fallback


def _trial(filtered: bool) -> Observation:
    def run(test: str) -> Outcome:
        try:
            if test in {_ONE, _TWO}:
                raise AssertionError("injected")
        except AssertionError:
            return Outcome.FAILED
        return Outcome.PASSED

    ids = {_TWO} if filtered else _IDS
    return Observation(
        fingerprint="stable",
        outcomes={k: run(k) for k in ids},
        fresh=True,
        filtered=filtered,
    )


def _predict() -> Selection:
    return _index().predict({_CORE: {"Leaf"}}, _IDS, _INPUTS)


def test_probe_misses_named_failure_outside_filter() -> None:
    probe, reference = _trial(True), _trial(False)

    missed = missed_failures(probe, reference, _predict(), _IDS, set())

    assert probe.outcomes[_TWO] == Outcome.FAILED
    assert missed == {_ONE}


@pytest.mark.parametrize(
    "field", ["fresh", "filtered", "fingerprint", "missing", "skip"]
)
def test_invalid_reference_cannot_certify_comparison(field: str) -> None:
    reference = _trial(False)
    if field == "missing":
        del reference.outcomes[_THREE]
    elif field == "skip":
        reference.outcomes[_THREE] = Outcome.SKIPPED
    else:
        reference = reference.model_copy(
            update={
                field: {"fresh": False, "filtered": True, "fingerprint": "mismatch"}[
                    field
                ]
            }
        )

    with pytest.raises(ValueError):
        _ = missed_failures(_trial(True), reference, _predict(), _IDS, set())
