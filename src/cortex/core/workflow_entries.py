"""Shared host entry mapping for generated plugins and workflow capture."""

import os
from enum import StrEnum
from pathlib import Path

from cortex.core.path_resolver import CortexResourceType, get_cortex_path

WORKFLOWS = {
    "plan": "plan.md",
    "do": "do-loop.md",
    "review": "review.md",
    "commit": "commit.md",
}
PACKAGE_ENV = "CORTEX_WORKFLOW_PACKAGE"


class WorkflowEntry(StrEnum):
    SOURCE = "source"
    SCRIPT = "script"


def workflow_package_root() -> Path | None:
    if os.environ.get("CORTEX_NATIVE_WORKFLOWS") != "1":
        return None
    location = os.environ.get(PACKAGE_ENV, "")
    package = (
        Path.from_uri(location) if location.startswith("file:") else Path(location)
    )
    if not package.is_absolute() or not package.is_dir():
        raise ValueError("Native workflow package missing or unavailable")
    return package


def workflow_prompts(root: Path, package: Path | None) -> Path:
    if package:
        return package / "synapse/prompts"
    default = get_cortex_path(root, CortexResourceType.SYNAPSE) / "prompts"
    return Path(os.environ.get("CORTEX_WORKFLOW_ROOT", str(default)))


def workflow_entries(
    pipeline: str, entry: WorkflowEntry | None, prompts: Path, package: Path | None
) -> list[Path]:
    name = "do" if pipeline == "implement" else pipeline
    if name != Path(name).name or name in ("", ".."):
        raise ValueError("Invalid workflow entry")
    if package and name in WORKFLOWS:
        if entry is not None:
            raise ValueError("Cannot override native workflow entry")
        return [package / "skills" / name / "SKILL.md", prompts / WORKFLOWS[name]]
    prompt = prompts / f"{name}.md"
    script = prompts / f"{name}.wf.js"
    if entry is not None:
        return [script if entry is WorkflowEntry.SCRIPT else prompt]
    # AI: Existing hosts without a selector use the combined procedure when
    # present. Bare handoffs still run the server phase contracts.
    paths = [path for path in (prompt, script) if path.exists()]
    if "CORTEX_WORKFLOW_ROOT" in os.environ and not paths:
        raise ValueError("Configured workflow source missing")
    return paths
