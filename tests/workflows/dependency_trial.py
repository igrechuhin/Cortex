"""Observation only. No code in the gate loads or trusts this test selector."""

import ast
from collections import defaultdict
from collections.abc import Iterable, Mapping
from enum import StrEnum
from pathlib import PurePosixPath

from pydantic import BaseModel


class Inputs(BaseModel, frozen=True):
    architecture: str
    toolchain: str
    environment: str
    resources: str


class Selection(BaseModel, frozen=True):
    impacted: frozenset[str]
    probe: frozenset[str]
    expression: str
    reasons: tuple[str, ...]
    fallback: tuple[str, ...]


def _module(path: str) -> str:
    return (
        path.removeprefix("src/")
        .removesuffix(".py")
        .replace("/", ".")
        .removesuffix(".__init__")
    )


def _names(node: ast.Import | ast.ImportFrom, path: str) -> Iterable[str]:
    if isinstance(node, ast.Import):
        return (entry.name for entry in node.names)
    parts = path.removeprefix("src/").removesuffix(".py").split("/")
    prefix = parts[: -node.level] if node.level else []
    base = ".".join([*prefix, node.module or ""]).strip(".")
    return [base, *(f"{base}.{entry.name}" for entry in node.names)]


def _edges(path: str, source: str, modules: Mapping[str, str]) -> tuple[set[str], bool]:
    edges: set[str] = set()
    dynamic = False
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for name in _names(node, path):
                while name:
                    if name in modules:
                        edges.add(modules[name])
                    name = name.rpartition(".")[0]
            dynamic |= any(alias.name == "*" for alias in node.names)
        # AI: Python can rebind even a direct call, including callbacks and aliases.
        if isinstance(node, ast.Call):
            dynamic = True
    return edges, dynamic


def changed_definitions(old: str, new: str) -> set[str]:
    """Find candidate definitions. Module-level effects still use file closure."""

    def definitions(source: str) -> dict[str, str]:
        return {
            node.name: ast.dump(node)
            for node in ast.parse(source).body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        }

    before, after = definitions(old), definitions(new)
    return {
        name
        for name in before.keys() | after.keys()
        if before.get(name) != after.get(name)
    }


def _closure(reverse: Mapping[str, frozenset[str]], seeds: set[str]) -> set[str]:
    result = seeds.copy()
    pending = list(result)
    while pending:
        new = reverse.get(pending.pop(), frozenset()) - result
        result.update(new)
        pending.extend(new)
    return result


def _file(test: str) -> str:
    return test.partition("::")[0]


def _probe(tests: set[str], inventory: set[str]) -> tuple[str, frozenset[str]]:
    # AI: A small file-level probe is provisional even if every assertion passes.
    chosen = sorted({PurePosixPath(_file(test)).name for test in tests})[:8]
    ids = frozenset(
        test for test in inventory if PurePosixPath(_file(test)).name in chosen
    )
    return " or ".join(chosen), ids


class ObservationIndex(BaseModel):
    inputs: Inputs
    calls: dict[str, frozenset[str]]
    reverse: dict[str, frozenset[str]]
    dynamic: frozenset[str]

    @classmethod
    def build(
        cls,
        sources: Mapping[str, str],
        calls: dict[str, frozenset[str]],
        inputs: Inputs,
    ) -> "ObservationIndex":
        modules = {_module(path): path for path in sources}
        reverse: dict[str, set[str]] = defaultdict(set)
        dynamic: set[str] = set()
        for path, source in sources.items():
            edges, unknown = _edges(path, source, modules)
            if unknown:
                dynamic.add(path)
            _ = reverse[path]
            for source_path in edges:
                reverse[source_path].add(path)
        for test, observations in calls.items():
            for observation in observations:
                path = observation.partition("@")[0]
                if path in sources:
                    reverse[path].add(_file(test))
        return cls(
            inputs=inputs,
            calls=calls,
            reverse={name: frozenset(users) for name, users in reverse.items()},
            dynamic=frozenset(dynamic),
        )

    def predict(
        self, changes: dict[str, set[str]], inventory: set[str], current: Inputs
    ) -> Selection:
        changed = set(changes)
        reached = _closure(self.reverse, changed)
        new = inventory - self.calls.keys()
        direct = {test for test in inventory if _file(test) in changed}
        seen = {test for test in inventory if self._matches(test, changes)}
        known = {test for test in inventory if _file(test) in reached} | new | seen
        reasons = (
            f"direct={len(direct)}",
            f"observed={len(seen)}",
            f"new={len(new)}",
            f"closure={len(known)}",
        )
        fallback = self._fallback(changed, reached, current)
        if self.calls.keys() - inventory:
            fallback.append("removed test")
        if not known:
            fallback.append("no known dependents")
        expression, probe = _probe(direct | new or seen or known, inventory)
        return Selection(
            impacted=frozenset(inventory if fallback else known),
            probe=probe,
            expression=expression,
            reasons=reasons,
            fallback=tuple(fallback),
        )

    def _matches(self, test: str, changes: dict[str, set[str]]) -> bool:
        for location in self.calls.get(test, frozenset()):
            path, _, definition = location.partition("@")
            if path in changes and definition.partition(".")[0] in changes[path]:
                return True
        return False

    def _fallback(
        self, changed: set[str], reached: set[str], current: Inputs
    ) -> list[str]:
        reasons: list[str] = []
        for field in Inputs.model_fields:
            if not getattr(current, field) or getattr(self.inputs, field) != getattr(
                current, field
            ):
                reasons.append(f"{field} changed or missing")
        if changed - self.reverse.keys():
            reasons.append("unknown path or resource")
        if any(PurePosixPath(path).name == "conftest.py" for path in reached):
            reasons.append("shared fixture setup")
        if self.dynamic:
            reasons.append("unresolved dynamic calls")
        if not changed:
            reasons.append("empty change set")
        return reasons


class Outcome(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    SKIPPED = "skipped"


class Observation(BaseModel):
    fingerprint: str
    outcomes: dict[str, Outcome]
    fresh: bool
    filtered: bool

    def skips(self) -> set[str]:
        return {key for key, value in self.outcomes.items() if value == Outcome.SKIPPED}


def missed_failures(
    probe: Observation,
    reference: Observation,
    prediction: Selection,
    inventory: set[str],
    excluded: set[str],
) -> set[str]:
    if (
        not reference.fresh
        or reference.filtered
        or not probe.filtered
        or not probe.fresh
    ):
        raise ValueError("Wrong execution scope or stale result")
    if not reference.fingerprint or probe.fingerprint != reference.fingerprint:
        raise ValueError("Changed inputs")
    if (
        reference.outcomes.keys() != inventory
        or probe.outcomes.keys() != prediction.probe
    ):
        raise ValueError("Unexpected test IDs")
    for observation in (reference, probe):
        if observation.skips() != excluded.intersection(observation.outcomes):
            raise ValueError("Unexpected skip")
    return {
        key
        for key, value in reference.outcomes.items()
        if value == Outcome.FAILED and probe.outcomes.get(key) != Outcome.FAILED
    }
