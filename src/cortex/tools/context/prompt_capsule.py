"""Read-only, source-backed project startup context with stable text bytes."""

from __future__ import annotations

import hashlib
from enum import StrEnum
from pathlib import Path, PurePosixPath

from markdown_it import MarkdownIt
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.reviewed_git_source import (
    ReviewedSourceUnavailable,
    read_reviewed_bytes,
    reviewed_revision,
)
from cortex.core.token_counter import TokenCounter

_CAPSULE_FILE = "prompt-capsules.json"
_DEFAULT_CHAR_BUDGET = 12_000


class CapsuleSlot(StrEnum):
    """Fixed project context slots, in stable serialization order."""

    IDENTITY = "identity"
    PREFERENCES = "preferences"
    CONSTRAINTS = "constraints"
    PRINCIPLES = "principles"
    CURRENT_STATE = "current-state"
    DECISIONS = "decisions"
    OPEN_QUESTIONS = "open-questions"


class CapsuleReference(BaseModel):
    """One explicit project-owned Markdown source section."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    slot: CapsuleSlot
    path: str = Field(min_length=1, max_length=512)
    section: str = Field(min_length=1, max_length=256)


class CapsuleManifest(BaseModel):
    """Reviewed manifest of canonical references, not a generated index."""

    model_config = ConfigDict(extra="forbid")
    slots: list[CapsuleReference] = Field(max_length=64)


class CapsuleRequest(BaseModel):
    """Bounded request options for the project capsule."""

    model_config = ConfigDict(extra="forbid")
    char_budget: int = Field(
        default=_DEFAULT_CHAR_BUDGET, ge=1, le=_DEFAULT_CHAR_BUDGET
    )


class CapsuleSource(BaseModel):
    """Provenance of a selected slot, separate from cacheable text."""

    slot: CapsuleSlot
    path: str
    section: str
    source_sha256: str


class CapsuleOmission(BaseModel):
    """Explain why a slot or the manifest could not be used."""

    slot: CapsuleSlot | None = None
    reason: str


class PromptCapsule(BaseModel):
    """Prompt-ready projection and independent completeness metadata."""

    text: str
    digest: str
    complete: bool
    populated: bool
    tokens: int
    sources: list[CapsuleSource]
    omissions: list[CapsuleOmission]


def _is_reviewed_document(relative: str) -> bool:
    if any(ord(character) < 32 for character in relative):
        return False
    path = PurePosixPath(relative)
    if path.is_absolute() or ".." in path.parts or str(path) != relative:
        return False
    if relative in {"AGENTS.md", "CLAUDE.md"}:
        return True
    if path.suffix != ".md":
        return False
    parts = path.parts
    return (len(parts) == 3 and parts[:2] == (".cortex", "memory-bank")) or (
        len(parts) >= 4 and parts[:3] == (".cortex", "wiki", "decisions")
    )


def extract_markdown_section(raw: bytes, heading: str) -> str:
    """Extract one nonempty, unambiguous Markdown heading and its section."""
    try:
        text = raw.decode("utf-8")
    except UnicodeError as exc:
        raise ReviewedSourceUnavailable("source is not UTF-8") from exc
    if "\x00" in text or not heading.startswith("#"):
        raise ReviewedSourceUnavailable("invalid source section")
    lines = text.splitlines()
    headings = [
        (token.map[0], int(token.tag[1:]))
        for token in MarkdownIt("commonmark").parse(text)
        if token.type == "heading_open" and token.level == 0 and token.map is not None
    ]
    selected = [(start, level) for start, level in headings if lines[start] == heading]
    if len(selected) != 1:
        raise ReviewedSourceUnavailable("source section missing or ambiguous")
    start, level = selected[0]
    end = next(
        (index for index, depth in headings if index > start and depth <= level),
        len(lines),
    )
    section = "\n".join(lines[start:end]).strip()
    if not "\n".join(lines[start + 1 : end]).strip():
        raise ReviewedSourceUnavailable("source section empty")
    return section


def _read_slot(
    root: Path, revision: str, reference: CapsuleReference
) -> tuple[str, CapsuleSource]:
    if not _is_reviewed_document(reference.path):
        raise ReviewedSourceUnavailable("source outside approved project documents")
    raw = read_reviewed_bytes(root, revision, reference.path)
    section = extract_markdown_section(raw, reference.section)
    source = CapsuleSource(
        slot=reference.slot,
        path=reference.path,
        section=reference.section,
        source_sha256=hashlib.sha256(raw).hexdigest(),
    )
    return section, source


def _result(
    text: str, sources: list[CapsuleSource], omissions: list[CapsuleOmission]
) -> PromptCapsule:
    return PromptCapsule(
        text=text,
        digest=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        complete=not omissions,
        populated=bool(sources),
        tokens=TokenCounter().count_tokens(text),
        sources=sources,
        omissions=omissions,
    )


def build_prompt_capsule(
    project_root: Path, char_budget: int = _DEFAULT_CHAR_BUDGET
) -> PromptCapsule:
    """Render explicitly reviewed, current Git sections without guessing or truncation."""
    request = CapsuleRequest(char_budget=char_budget)
    root = project_root.resolve()
    try:
        revision = reviewed_revision(root)
        manifest_path = get_cortex_path(root, CortexResourceType.CONFIG) / _CAPSULE_FILE
        raw = read_reviewed_bytes(
            root, revision, manifest_path.relative_to(root).as_posix()
        )
        manifest = CapsuleManifest.model_validate_json(raw)
    except ReviewedSourceUnavailable as exc:
        return _result(
            "", [], [CapsuleOmission(reason=f"capsule manifest unavailable: {exc}")]
        )
    except (ValidationError, UnicodeError, ValueError):
        return _result("", [], [CapsuleOmission(reason="invalid capsule manifest")])
    return render_prompt_capsule(root, revision, manifest, request)


def render_prompt_capsule(
    root: Path, revision: str, manifest: CapsuleManifest, request: CapsuleRequest
) -> PromptCapsule:
    """Render the supplied manifest from exact reviewed project source bytes."""
    blocks: list[str] = []
    sources: list[CapsuleSource] = []
    omissions: list[CapsuleOmission] = []
    for slot in CapsuleSlot:
        references = [item for item in manifest.slots if item.slot == slot]
        if len(references) != 1:
            omissions.append(
                CapsuleOmission(
                    slot=slot, reason="missing" if not references else "conflict"
                )
            )
            continue
        try:
            section, source = _read_slot(root, revision, references[0])
        except ReviewedSourceUnavailable as exc:
            omissions.append(CapsuleOmission(slot=slot, reason=str(exc)))
            continue
        block = f"[{slot.value}]\n{section}"
        if len("\n\n".join([*blocks, block])) > request.char_budget:
            omissions.append(CapsuleOmission(slot=slot, reason="budget"))
            continue
        blocks.append(block)
        sources.append(source)
    return _result("\n\n".join(blocks), sources, omissions)
