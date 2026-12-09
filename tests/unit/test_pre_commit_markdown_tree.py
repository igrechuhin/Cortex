"""Regression tests for link evidence from the exact Git candidate."""

import json
import subprocess
from pathlib import Path

from cortex.tools.execution.pre_commit_markdown_tree import find_broken_staged_links


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", *args], cwd=root, encoding="utf-8", timeout=10
    ).strip()


def _write(root: Path, path: str, content: str) -> None:
    file = root / path
    file.parent.mkdir(parents=True, exist_ok=True)
    _ = file.write_text(content, encoding="utf-8")


def test_links_are_bound_to_the_requested_tree(tmp_path: Path) -> None:
    _ = _git(tmp_path, "init", "-q")
    report = "research/history/report.mdc"
    _write(
        tmp_path,
        report,
        "[New](new.txt) [Unstaged](unstaged.txt) [Deleted](deleted.txt)\n",
    )
    for name in ("new.txt", "deleted.txt"):
        _write(tmp_path, f"research/history/{name}", "data\n")
    _ = _git(tmp_path, "add", ".")
    _ = _git(tmp_path, "rm", "--cached", "-f", "research/history/deleted.txt")
    tree = _git(tmp_path, "write-tree")
    _write(tmp_path, "research/history/unstaged.txt", "data\n")
    _write(tmp_path, report, "# Unstaged edit hides the links\n")

    broken = find_broken_staged_links(tmp_path, tree)
    _ = _git(tmp_path, "add", ".")

    assert [(link.source_file, link.target) for link in broken] == [
        (report, "unstaged.txt"),
        (report, "deleted.txt"),
    ]
    assert find_broken_staged_links(tmp_path, tree) == broken


def test_staged_links_follow_commonmark_and_repository_paths(tmp_path: Path) -> None:
    _ = _git(tmp_path, "init", "-q")
    _write(
        tmp_path,
        "research/report.md",
        """# Report

[Events](<../data/event (one).json#start> "title")
[Notes][dataset] ![Image](../data/chart.png)
[Folder](../data/) [Anchor](#report) [DNS](https://example.invalid/no-file)
[Protocol relative](//example.invalid/no-file)

`[Literal](absent-inline.md)`

~~~text
[Code](absent-fence.md)
~~~

[Missing data][missing]
[Wrong case](../data/CHART.png) [Escaped root](%2Fdata/chart.png)

[dataset]: ../data/hash%23name.json?mode=read
[missing]: ../data/missing.json
""",
    )
    for name in ("event (one).json", "chart.png", "hash#name.json"):
        _write(tmp_path, f"data/{name}", "data\n")
    _ = _git(tmp_path, "add", ".")

    broken = find_broken_staged_links(tmp_path, _git(tmp_path, "write-tree"))

    assert [link.target for link in broken] == [
        "../data/missing.json",
        "../data/CHART.png",
        "%2Fdata/chart.png",
    ]


def test_staged_links_require_symlink_destinations_inside_tree(tmp_path: Path) -> None:
    root = tmp_path / "repo"
    root.mkdir()
    _ = _git(root, "init", "-q")
    _write(tmp_path, "machine-only.json", "{}\n")
    _write(root, "results/receipt.json", "{}\n")
    (root / "alias").symlink_to("results")
    (root / "external").symlink_to("../machine-only.json")
    (root / "loop").symlink_to("loop")
    _write(
        root,
        "report.md",
        "[Evidence](alias/receipt.json) [Local only](../machine-only.json)\n"
        + "[Indirect](external) [Cycle](loop) [Missing prefix](absent/../report.md)\n",
    )
    _ = _git(root, "add", ".")

    broken = find_broken_staged_links(root, _git(root, "write-tree"))

    assert [link.target for link in broken] == [
        "../machine-only.json",
        "external",
        "loop",
        "absent/../report.md",
    ]


def test_staged_links_use_ownership_from_the_same_tree(tmp_path: Path) -> None:
    _ = _git(tmp_path, "init", "-q")
    _write(tmp_path, ".agents/skills/vendor/SKILL.md", "[Upstream](other.md)\n")
    _write(tmp_path, ".agents/skills/local/SKILL.md", "[Project](other.md)\n")
    _write(
        tmp_path,
        "skills-lock.json",
        json.dumps(
            {
                "version": 1,
                "skills": {
                    "vendor": {
                        "source": "example/skills",
                        "sourceType": "github",
                        "skillPath": "skills/vendor/SKILL.md",
                        "computedHash": "0" * 64,
                    }
                },
            }
        ),
    )
    _ = _git(tmp_path, "add", ".")
    (tmp_path / "skills-lock.json").unlink()

    broken = find_broken_staged_links(tmp_path, _git(tmp_path, "write-tree"))

    assert [link.source_file for link in broken] == [".agents/skills/local/SKILL.md"]


def _commit_submodule(root: Path, message: str) -> None:
    _ = _git(root, "add", ".")
    _ = _git(
        root,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@example.invalid",
        "-c",
        "commit.gpgSign=false",
        "commit",
        "-qm",
        message,
    )


def test_staged_links_use_pinned_submodule_objects(tmp_path: Path) -> None:
    _ = _git(tmp_path, "init", "-q")
    dependency = tmp_path / "dependency"
    dependency.mkdir()
    _ = _git(dependency, "init", "-q")
    _write(dependency, "old.md", "# Pinned\n")
    _commit_submodule(dependency, "Pinned")
    _write(
        tmp_path,
        "report.md",
        "[Pinned](dependency/old.md) [Worktree only](dependency/new.md)\n",
    )
    _ = _git(tmp_path, "add", "--no-warn-embedded-repo", ".")
    tree = _git(tmp_path, "write-tree")
    _write(dependency, "new.md", "# Newer checkout\n")
    (dependency / "old.md").unlink()
    _commit_submodule(dependency, "Newer")

    broken = find_broken_staged_links(tmp_path, tree)

    assert [link.target for link in broken] == ["dependency/new.md"]
