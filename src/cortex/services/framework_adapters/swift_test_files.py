"""Verify changed-file Swift Testing scope using native discovery and Swift syntax."""

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

# BELIEF: The Swift frontend's parse dump indents immediate children two spaces
# beyond the declaration. Unsupported dump shapes leave the source unmapped.
_FUNCTION = re.compile(rb'^([ ]*)\(func_decl [^\n]+?\] "([^"\n]+)"', re.M)
_BRACE_RANGE = (
    rb"\(brace_stmt range=\[<stdin>:(\d+):(\d+) - (?:line:|<stdin>:)(\d+):(\d+)\]"
)
_PRIVATE = rb"\(access_control_attr [^\n]+ access_level=(?:private|fileprivate)\)"
_SIMPLE_NAME = re.compile(rb"([A-Za-z_][A-Za-z_0-9]*)\(")
_MAX_SOURCE_BYTES = 256 * 1024
SWIFT_PARSE_TIMEOUT_SECONDS = 30


class SwiftTestFiles(BaseModel):
    """Changed Swift test source paths and their owning modules."""

    base: str
    paths: dict[str, str]

    def select(self, root: Path, sources: dict[str, str]) -> frozenset[str]:
        """Require a compiled case and locally scoped changes for every file."""
        selected: set[str] = set()
        for relative, target in self.paths.items():
            path = root / relative
            cases = {
                case
                for case, source in sources.items()
                if source == str(path) and case.partition(".")[0] == target
            }
            if not cases or path.resolve() != path:
                raise ValueError(f"No exact Swift Testing inventory for {relative}")
            before = _baseline(root, self.base, relative)
            after = path.read_bytes()
            functions = frozenset(
                case.rsplit("/", 1)[-1].split(".", 1)[-1] for case in cases
            )
            if not has_local_test_changes(before, after, functions):
                raise ValueError(
                    f"Swift test changes may affect other files: {relative}"
                )
            selected.update(cases)
        return frozenset(selected)


@dataclass(frozen=True)
class _FunctionBody:
    name: bytes
    start: int
    end: int
    private: bool


def _baseline(root: Path, base: str, relative: str) -> bytes:
    return subprocess.check_output(
        ["git", "cat-file", "blob", f"{base}:{relative}"],
        cwd=root,
        stderr=subprocess.DEVNULL,
        timeout=5,
    )


def _parse_bodies(source: bytes) -> list[_FunctionBody]:
    if len(source) > _MAX_SOURCE_BYTES or b"#sourceLocation" in source:
        raise ValueError("Unsupported Swift test source")
    result = subprocess.run(
        ["swiftc", "-frontend", "-dump-parse", "-"],
        input=source,
        capture_output=True,
        check=True,
        timeout=SWIFT_PARSE_TIMEOUT_SECONDS,
    )
    offsets = [0, *(newline.end() for newline in re.finditer(rb"\n", source))]
    bodies: list[_FunctionBody] = []
    for decl in _FUNCTION.finditer(result.stdout):
        body = _function_body(source, result.stdout, decl, offsets)
        if body is not None:
            bodies.append(body)
    return bodies


def _function_body(
    source: bytes, tree: bytes, decl: re.Match[bytes], offsets: list[int]
) -> _FunctionBody | None:
    indent, name = decl.groups()
    tail = tree[decl.end() :]
    sibling = re.search(rb"^ {0,%d}\(" % len(indent), tail, re.M)
    children = tail[: sibling.start()] if sibling else tail
    prefix = rb"^" + indent + b"  "
    span = re.search(prefix + _BRACE_RANGE, children, re.M)
    if span is None:
        return None
    first, column, last, end_column = map(int, span.groups())
    if not 1 <= first <= last <= len(offsets):
        raise ValueError("Unsupported Swift function body line range")
    start = offsets[first - 1] + column - 1
    end = offsets[last - 1] + end_column - 1
    if source[start : start + 1] != b"{" or source[end : end + 1] != b"}":
        raise ValueError("Unsupported Swift function body coordinates")
    private = re.search(prefix + _PRIVATE, children, re.M) is not None
    return _FunctionBody(name, start + 1, end, private)


def _without_bodies(source: bytes, bodies: list[_FunctionBody]) -> bytes:
    for body in reversed(bodies):
        source = source[: body.start] + source[body.end :]
    return source


def _local_bodies(source: bytes, names: frozenset[bytes]) -> list[_FunctionBody]:
    parsed = _parse_bodies(source)
    # AI: Only uniquely named, non-overlapping functions can be mapped from
    # case IDs. Private helpers must also have no callers outside this set.
    unique = {body.name for body in parsed if body.name in names}
    if len(unique) != sum(body.name in names for body in parsed):
        return []
    bodies: list[_FunctionBody] = []
    for body in parsed:
        if bodies and body.start < bodies[-1].end:
            continue
        if body.name in unique or (body.private and _SIMPLE_NAME.match(body.name)):
            bodies.append(body)
    return _exclude_shared_helpers(source, bodies, unique)


def _exclude_shared_helpers(
    source: bytes, bodies: list[_FunctionBody], tests: set[bytes]
) -> list[_FunctionBody]:
    # AI: Once a helper is excluded, its own body may expose other helpers
    # to shared callers. Keep pruning until the remaining bodies are closed.
    while True:
        outside = _without_bodies(source, bodies)
        local = [
            body
            for body in bodies
            if body.name in tests or _references(outside, body.name) == 1
        ]
        if local == bodies:
            return local
        bodies = local


def _references(source: bytes, signature: bytes) -> int:
    match = _SIMPLE_NAME.match(signature)
    return len(re.findall(rb"\b" + match[1] + rb"\b", source)) if match else 0


def has_local_test_changes(
    before: bytes, after: bytes, functions: frozenset[str]
) -> bool:
    """Prove that both versions differ only inside mapped file-local bodies."""
    names = frozenset(name.encode() for name in functions)
    old = _local_bodies(before, names)
    new = _local_bodies(after, names)
    return (
        bool(old)
        and bool(new)
        and [body.name for body in old] == [body.name for body in new]
        and _without_bodies(before, old) == _without_bodies(after, new)
    )
