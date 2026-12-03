"""
Unified memory bank mutation tool: roadmap and append operations.

Consolidates roadmap (add/remove entry/section) and append_entry
(progress/active_context) into a single operation-based dispatcher.
Reduces tool count by 1.
"""

from __future__ import annotations

import json
from typing import NamedTuple

from cortex.core.constants import MCP_TOOL_TIMEOUT_MEDIUM, MemoryBankFile
from cortex.core.context_logging import MCPContext
from cortex.core.mcp_annotations import safe_write_annotations
from cortex.core.mcp_stability import ensure_usage_context, mcp_tool_wrapper
from cortex.core.models import OperationStatus
from cortex.server import mcp

# Operation name constants for validation
_ROADMAP_OPS = frozenset({"roadmap_add", "roadmap_remove", "roadmap_remove_section"})
_APPEND_OPS = frozenset({"progress_append", "active_context_append"})
_VALID_OPS = _ROADMAP_OPS | _APPEND_OPS


class UpdateRequest(NamedTuple):
    operation: str
    section: str | None
    entry_text: str | None
    position: str
    change_description: str | None
    entry_contains: str | None
    section_heading_contains: str | None
    date_str: str | None
    title: str | None
    summary: str | None
    skip_classification: bool


def _error_invalid_operation(operation: str) -> str:
    from cortex.tools.plans.roadmap_operations_models import AddRoadmapEntryResult

    return AddRoadmapEntryResult(
        status=OperationStatus.ERROR,
        file_name=MemoryBankFile.ROADMAP,
        message=f"Invalid operation '{operation}'. Use: roadmap_add, roadmap_remove, roadmap_remove_section, progress_append, active_context_append.",
        line_inserted=None,
        section=None,
        error="Invalid operation",
    ).model_dump_json()


def _retired_log_append_error() -> str:
    return json.dumps(
        {
            "status": OperationStatus.ERROR,
            "file_name": MemoryBankFile.LOG,
            "message": "The Markdown operations log is retired. Existing logs remain readable.",
            "line_inserted": None,
            "error": "Operations log retired",
        }
    )


@mcp.tool(
    annotations=safe_write_annotations("Update Memory Bank (Roadmap & Append)"),
    output_schema=None,
)
@ensure_usage_context
@mcp_tool_wrapper(timeout=MCP_TOOL_TIMEOUT_MEDIUM)
# fmt: off
async def update_memory_bank(
    operation: str = "roadmap_add", section: str | None = None, entry_text: str | None = None,
    position: str = "last", change_description: str | None = None, entry_contains: str | None = None,
    section_heading_contains: str | None = None, date_str: str | None = None, title: str | None = None,
    summary: str | None = None, operation_type: str | None = None, skip_classification: bool = False,
    ctx: MCPContext | None = None,
) -> str:
# fmt: on
    """Add/remove roadmap entries and append memory-bank entries.

    USE WHEN: You need a single memory-bank mutation entrypoint for roadmap
    edits (add/remove section entries) or append-style updates for progress,
    and active context.

    DO NOT use this tool for free-form markdown rewrites; Prefer targeted
    operation modes so validation and sync rules remain enforceable.

    EXAMPLES:
    - update_memory_bank(operation="roadmap_add", section="pending",
      entry_text="- Improve retrieval scoring")
    - update_memory_bank(operation="progress_append", date_str="2026-04-14",
      entry_text="Implemented typed memory reader")
    """
    if operation == "log_append":
        return _retired_log_append_error()
    request = UpdateRequest(
        operation,
        section,
        entry_text,
        position,
        change_description,
        entry_contains,
        section_heading_contains,
        date_str,
        title,
        summary,
        skip_classification,
    )
    if operation not in _VALID_OPS:
        return _error_invalid_operation(operation)
    return await _dispatch_update_memory_bank(request, ctx)


async def _handle_roadmap_op(
    operation: str,
    section: str | None,
    entry_text: str | None,
    position: str,
    change_description: str | None,
    entry_contains: str | None,
    section_heading_contains: str | None,
    ctx: MCPContext | None,
) -> str:
    """Delegate roadmap operations to roadmap_impl."""
    from cortex.tools.plans.roadmap import roadmap_impl

    op_map = {
        "roadmap_add": "add_entry",
        "roadmap_remove": "remove_entry",
        "roadmap_remove_section": "remove_section",
    }
    return await roadmap_impl(
        operation=op_map[operation],
        section=section,
        entry_text=entry_text,
        position=position,
        change_description=change_description,
        entry_contains=entry_contains,
        section_heading_contains=section_heading_contains,
        ctx=ctx,
    )


async def _handle_append_op(
    operation: str,
    date_str: str | None,
    entry_text: str | None,
    title: str | None,
    summary: str | None,
    skip_classification: bool,
    ctx: MCPContext | None,
) -> str:
    """Delegate append operations to append_entry_impl."""
    from cortex.tools.plans.append_entry_dispatcher import append_entry_impl

    op_map = {
        "progress_append": "progress",
        "active_context_append": "active_context",
    }
    return await append_entry_impl(
        operation=op_map[operation],
        date_str=date_str,
        entry_text=entry_text,
        title=title,
        summary=summary,
        skip_classification=skip_classification,
        ctx=ctx,
    )


def _progress_append_validation_error() -> str:
    from cortex.tools.plans.roadmap_operations_models import AppendProgressEntryResult

    return AppendProgressEntryResult(
        status=OperationStatus.ERROR,
        file_name=MemoryBankFile.PROGRESS,
        message=(
            "progress_append requires 'date_str' and 'entry_text'. "
            "Did you mean to pass 'title'/'summary'? "
            "Those are for active_context_append, not progress_append."
        ),
        line_inserted=None,
        error="Missing date_str or entry_text",
    ).model_dump_json()


def _active_context_append_validation_error() -> str:
    from cortex.tools.plans.roadmap_operations_models import (
        AppendActiveContextEntryResult,
    )

    return AppendActiveContextEntryResult(
        status=OperationStatus.ERROR,
        file_name=MemoryBankFile.ACTIVE_CONTEXT,
        message=(
            "active_context_append requires 'date_str', 'title', and 'summary'. "
            "Did you mean to pass 'entry_text'? "
            "That is for progress_append, not active_context_append."
        ),
        line_inserted=None,
        error="Missing date_str, title, or summary",
    ).model_dump_json()


def validate_append_op_params(request: UpdateRequest) -> str | None:
    """Return an error JSON string if operation-specific required params are absent."""
    if request.operation == "progress_append":
        if not request.date_str or request.entry_text is None:
            return _progress_append_validation_error()
    if request.operation == "active_context_append":
        if not request.date_str or not request.title or request.summary is None:
            return _active_context_append_validation_error()
    return None


async def _dispatch_memory_bank_update(
    request: UpdateRequest, ctx: MCPContext | None
) -> str:
    if request.operation in _ROADMAP_OPS:
        return await _handle_roadmap_op(
            request.operation,
            request.section,
            request.entry_text,
            request.position,
            request.change_description,
            request.entry_contains,
            request.section_heading_contains,
            ctx,
        )
    return await _handle_append_op(
        request.operation,
        request.date_str,
        request.entry_text,
        request.title,
        request.summary,
        request.skip_classification,
        ctx,
    )


async def _dispatch_update_memory_bank(
    request: UpdateRequest, ctx: MCPContext | None
) -> str:
    """Route to roadmap_impl or append_entry_impl based on operation."""
    if request.operation in _APPEND_OPS:
        early_error = validate_append_op_params(request)
        if early_error is not None:
            return early_error
    return await _dispatch_memory_bank_update(request, ctx)
