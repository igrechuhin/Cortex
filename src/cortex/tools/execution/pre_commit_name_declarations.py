"""Find declaration names without interpreting comments or literal text."""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator

_SWIFT_LEXEME = re.compile(
    r'//[^\n]*|(?P<block>/\*)|(?P<hashes>\#*)(?P<quote>"""|")'
    + r"|(?P<extended_regex>\#+/)|(?P<word>`?[^\W\d]\w*`?)|\S"
)
_SWIFT_BLOCK_EDGE = re.compile(r"/\*|\*/")
_SWIFT_BARE_REGEX = re.compile(r"/(?=\S)(?:\\.|[^/\n\\])+?(?<=\S)/")
_SWIFT_REGEX_CONTEXT = frozenset({"", "=", "(", "[", ",", ":", "return"})
_SWIFT_DECLARATION = frozenset(
    {"actor", "class", "enum", "func", "let", "protocol", "struct", "typealias", "var"}
)


def python_declarations(source: bytes) -> Iterator[tuple[str, int]]:
    """Yield Python type, function, parameter, and first binding names."""
    try:
        tree = ast.parse(source)
    except (SyntaxError, ValueError):
        # AI: The language gate reports invalid syntax with its own diagnostics.
        return
    bindings: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            yield node.name, node.lineno
        elif isinstance(node, ast.arg):
            yield node.arg, node.lineno
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            if node.id not in bindings:
                bindings.add(node.id)
                yield node.id, node.lineno


def _skip_swift_block(source: str, start: int) -> int:
    depth = 1
    for edge in _SWIFT_BLOCK_EDGE.finditer(source, start):
        depth += 1 if edge.group() == "/*" else -1
        if depth == 0:
            return edge.end()
    return len(source)


def _skip_swift_interpolation(source: str, start: int) -> int:
    depth = 1
    for token in _swift_lexemes(source, start):
        if token.group() == "(":
            depth += 1
        elif token.group() == ")":
            depth -= 1
            if not depth:
                return token.end()
    return len(source)


def _skip_swift_string(source: str, start: int, quote: str, hashes: str) -> int:
    closing = quote + hashes
    escape = "\\" + hashes
    edge = re.compile(f"{re.escape(closing)}|{re.escape(escape)}")
    while match := edge.search(source, start):
        if match.group() == closing:
            return match.end()
        start = match.end()
        if source[start : start + 1] == "(":
            start = _skip_swift_interpolation(source, start + 1)
        else:
            start += 1
    return len(source)


def _swift_lexemes(source: str, start: int = 0) -> Iterator[re.Match[str]]:
    previous = ""
    while token := _SWIFT_LEXEME.search(source, start):
        start = token.end()
        value = token.group()
        if token.group("block"):
            start = _skip_swift_block(source, start)
        elif value.startswith("//"):
            continue
        elif quote := token.group("quote"):
            start = _skip_swift_string(source, start, quote, token.group("hashes"))
        elif token.group("extended_regex"):
            start = _skip_swift_string(source, start, "/", value[:-1])
        elif (
            value == "/"
            and previous in _SWIFT_REGEX_CONTEXT
            and (regex := _SWIFT_BARE_REGEX.match(source, token.start()))
        ):
            start = regex.end()
        else:
            yield token
            previous = value


def swift_declarations(source: bytes) -> Iterator[tuple[str, int]]:
    """Yield the names of simple Swift declarations."""
    text = source.decode("utf-8", errors="replace")
    previous = ""
    expects_name = False
    offset = 0
    line = 1
    for token in _swift_lexemes(text):
        value = token.group()
        is_keyword = value in _SWIFT_DECLARATION
        if expects_name and token.group("word") and not is_keyword:
            line += text.count("\n", offset, token.start())
            offset = token.start()
            yield value.strip("`"), line
        expects_name = is_keyword and previous not in {".", "import"}
        previous = value
