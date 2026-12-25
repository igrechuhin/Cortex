"""Exercise the actual reader command and compare every documented observation."""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import TypeAdapter

from tests.workflows.scenarios import PROMPTS

pytestmark = pytest.mark.timeout(75)

_ROOT = Path(__file__).resolve().parents[2]
_LINK = "docs/guides/workflows.md#run-the-workflow-demos"
_MODULE = "tests.workflows.walkthrough"
_ROW = re.compile(r"^\| \[([^\]]+)\]\(#([a-z-]+)\) \| `([^`]+)` \| `([^`]+)` \|$", re.M)


def _run() -> dict[str, str]:
    result = subprocess.run(
        [sys.executable, "-B", "-m", _MODULE],
        cwd=_ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return TypeAdapter(dict[str, str]).validate_json(result.stdout)


def _guide(readme: str) -> str:
    assert f"]({_LINK})" in readme, "README link"
    path, anchor = _LINK.split("#")
    guide = (_ROOT / path).read_text()
    assert f"## {anchor.replace('-', ' ').capitalize()}\n" in guide
    assert f".venv/bin/python -B -m {_MODULE}\n" in guide
    return guide


def _verify(guide: str, actual: dict[str, str]) -> None:
    rows = _ROW.findall(guide)
    assert len(rows) == len(actual) == 13, "walkthrough rows"
    assert len({row[1] for row in rows}) == len(rows), "duplicate target"
    assert len({row[2] for row in rows}) == len(rows), "duplicate command"
    for label, anchor, command, expected in rows:
        assert label.lower().replace(" ", "-") == anchor, "broken target"
        assert guide.count(f"### {label}\n") == 1, "missing heading"
        assert command in actual, f"unsupported command {command}"
        assert actual[command] == expected, f"incorrect result for {command}"


@pytest.fixture(scope="module")
def observations() -> dict[str, str]:
    first = _run()
    assert first == _run(), "different results from identical demo inputs"
    return first


def test_published_walkthrough_matches_executed_decisions(
    observations: dict[str, str],
) -> None:
    guide = _guide((_ROOT / "README.md").read_text())
    manifest = json.loads((PROMPTS / "prompts-manifest.json").read_text())
    names = {
        item["file"]
        for category in manifest["categories"].values()
        for item in category["prompts"]
    }

    _verify(guide, observations)

    assert {"plan.md", "do.md", "commit.md"} <= names
    for command in ("do", "commit"):
        assert "--preview" in (PROMPTS / f"{command}.md").read_text()
    assert "simulates agent work" in guide and "simulated local commit" in guide


@pytest.mark.parametrize(
    ("original", "corruption", "reason"),
    [
        ("#select-tests", "#wrong-target", "broken target"),
        ("/cortex:do --preview", "/cortex:do --wrong", "unsupported command"),
        ("same_run=yes", "same_run=no", "incorrect result"),
        ("calls=8", "calls=7", "incorrect result"),
        ("scope=full", "scope=affected", "incorrect result"),
    ],
)
def test_false_walkthrough_fails_checked_examples(
    observations: dict[str, str], original: str, corruption: str, reason: str
) -> None:
    guide = _guide((_ROOT / "README.md").read_text())
    changed = guide.replace(original, corruption, 1)

    with pytest.raises(AssertionError, match=reason):
        _verify(changed, observations)


def test_broken_walkthrough_link_fails() -> None:
    readme = (_ROOT / "README.md").read_text()

    with pytest.raises(AssertionError, match="README link"):
        _ = _guide(readme.replace(_LINK, "missing.md"))
