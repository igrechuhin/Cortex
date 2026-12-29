"""Session Start Tool

This module provides the session_start tool that combines orientation tasks
(reading progress, checking git status, loading active context, health check)
into a single call - reducing tokens and time agents spend getting their bearings
at the start of every session.

Implementation is split across:
- session_start_tools: orchestration, roadmap parsing, git, task locking, tool entry
- session_health: health summary and MCP health check
- session_brief: brief building (suggestions, assembly)

Total: 1 tool
- session_start: Single tool replacing 3-5 manual orientation calls
"""

import asyncio
import json
import logging
import os
import re
from pathlib import Path
from typing import cast

from cortex.core.async_subprocess import reap_orphaned_subprocess
from cortex.core.constants import MCP_TOOL_TIMEOUT_FAST
from cortex.core.context_logging import MCPContext, log_client
from cortex.core.file_system import FileSystemManager
from cortex.core.mcp_stability import (
    ensure_usage_context,
    mcp_tool_wrapper,
)
from cortex.core.models import GitCommandResult
from cortex.core.path_resolver import CortexResourceType, get_cortex_path
from cortex.core.security import acquire_git_operation_slot
from cortex.core.token_counter import TokenCounter
from cortex.core.usage_context import (
    get_current_managers,
    get_or_resolve_project_root,
)
from cortex.managers.types import ManagersDict
from cortex.managers.utils import get_manager
from cortex.tools.models_base import ToolResultStatus
from cortex.tools.plans.entries_content import extract_plan_path_from_bullet
from cortex.tools.plans.plan_graph import registered_work_items
from cortex.tools.session.brief import (
    build_session_brief,
    cap_session_brief_payload,
    load_memory_bank_files,
)
from cortex.tools.session.experience_recall_brief import (
    merge_experience_recall_into_brief,
)
from cortex.tools.session.models import (
    GitStatusSummary,
    SessionBrief,
    SessionStartErrorResult,
    SessionStartResult,
    SessionStartResultUnion,
)
from cortex.tools.session.predictions_brief import merge_predictions_into_brief
from cortex.tools.session.session_goal_brief import merge_session_goal_into_brief

logger = logging.getLogger(__name__)


def _session_start_union_to_json(result: SessionStartResultUnion) -> str:
    """Serialize session start result and verify JSON is parseable (stdlib)."""
    raw = result.model_dump_json(exclude_none=True)
    if isinstance(result, SessionStartErrorResult):
        return raw
    try:
        json.loads(raw)
    except json.JSONDecodeError:
        logger.exception("SessionStartResult JSON round-trip failed")
        return SessionStartErrorResult(
            status=ToolResultStatus.ERROR,
            error=(
                "Session brief produced invalid JSON after serialization; "
                "try again or report."
            ),
        ).model_dump_json(exclude_none=True)
    return raw


def _session_has_context_telemetry(project_root: Path) -> bool:
    """Return True when current session already has context-call telemetry."""
    from cortex.core.session_logger import get_session_log_path, read_session_log

    session_log = read_session_log(get_session_log_path(project_root))
    return session_log is not None and bool(session_log.load_context_calls)


def _record_session_start_spend(project_root: Path, token_count: int) -> None:
    """Record this session_start brief's already-computed token count once.

    Tolerates I/O errors so a spend-tracking failure never fails session().
    """
    from cortex.core.session_logger import record_spend_tokens

    try:
        _ = record_spend_tokens(project_root, token_count)
    except OSError as e:
        logger.debug("record_spend_tokens failed for %s: %s", project_root, e)


def _seed_session_start_context_telemetry(
    project_root: Path,
    token_count: int,
) -> None:
    """Write one early-session telemetry row for context analysis, once per session."""
    if _session_has_context_telemetry(project_root):
        return
    from cortex.core.session_logger import log_load_context_call

    # Keep this non-synthetic and internally consistent so it remains rollup-eligible.
    log_load_context_call(
        project_root=project_root,
        task_description="Session orientation bootstrap",
        token_budget=max(token_count, 1),
        strategy="session_start",
        selected_files=["activeContext.md", "roadmap.md"],
        selected_sections={},
        total_tokens=max(token_count, 1),
        utilization=1.0,
        excluded_files=[],
        relevance_scores={},
        role="feature",
    )


def parse_roadmap_sections(content: str) -> dict[str, tuple[int, int]]:
    """Parse roadmap to get section boundaries. Returns {section_id: (start_line, end_line)}."""
    sections: dict[str, tuple[int, int]] = {}
    lines = content.split("\n")
    header_pattern = re.compile(r"^(#{2,3})\s+(.+)$")
    header_to_section = {
        "Blockers (ASAP Priority)": "blockers",
        "Active Work (in progress)": "active_work",
        "Future Enhancements": "future",
        "Pending plans (from .cortex/plans)": "pending",
    }
    current_section_name: str | None = None
    current_section_start = 0
    for i, line in enumerate(lines):
        match = header_pattern.match(line)
        if not match:
            continue
        header_text = match.group(2)
        section_id = header_to_section.get(header_text)
        if current_section_name is not None:
            sections[current_section_name] = (current_section_start, i - 1)
        if section_id:
            current_section_name = section_id
            current_section_start = i
    if current_section_name is not None:
        sections[current_section_name] = (current_section_start, len(lines) - 1)
    return sections


def _create_error_result(msg: str) -> GitCommandResult:
    """Create error GitCommandResult."""
    return GitCommandResult(
        success=False, stdout="", stderr=msg, returncode=None, error=msg
    )


def git_worktree_environment() -> dict[str, str]:
    """Do not inherit a caller's repository/index/namespace redirection."""
    env = os.environ.copy()
    for name in (
        "GIT_DIR",
        "GIT_WORK_TREE",
        "GIT_COMMON_DIR",
        "GIT_INDEX_FILE",
        "GIT_NAMESPACE",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    ):
        _ = env.pop(name, None)
    env["GIT_OPTIONAL_LOCKS"] = "0"
    return env


async def _spawn_git_process(
    cmd: list[str], cwd: Path | None, env: dict[str, str] | None
) -> asyncio.subprocess.Process:
    """Start a Git subprocess with captured output and caller configuration."""
    return await asyncio.create_subprocess_exec(
        *cmd,
        cwd=str(cwd) if cwd else None,
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )


async def run_git_command(
    cmd: list[str],
    cwd: Path | None = None,
    timeout: float = 5.0,
    *,
    env: dict[str, str] | None = None,
) -> GitCommandResult:
    """Run a git command asynchronously with timeout."""
    await acquire_git_operation_slot()
    process: asyncio.subprocess.Process | None = None
    try:
        async with asyncio.timeout(timeout):
            process = await _spawn_git_process(cmd, cwd, env)
            stdout, stderr = await process.communicate()
    except TimeoutError:
        await reap_orphaned_subprocess(process)
        return _create_error_result(f"Command timed out after {timeout}s")
    except Exception as e:
        await reap_orphaned_subprocess(process)
        return _create_error_result(str(e))
    else:
        assert process is not None
        return GitCommandResult(
            success=process.returncode == 0,
            stdout=stdout.decode("utf-8", errors="replace"),
            stderr=stderr.decode("utf-8", errors="replace"),
            returncode=process.returncode,
        )


async def _check_task_available_safe(project_root: Path | None, title: str) -> bool:
    """Check if task is available, returning True on error (don't block)."""
    if project_root is None:
        return True
    from cortex.tools.session.task_locking import check_task_available

    try:
        return await check_task_available(project_root, title)
    except Exception:
        logger.debug("Lock check failed for %s, continuing anyway", title)
        return True


async def _process_pending_line(
    line: str, project_root: Path | None
) -> tuple[str | None, str | None]:
    """Process a PENDING line and return (work_item, plan_path) or (None, None)."""
    match = re.match(
        r"^-\s*\*\*(.+?)\*\*\s*[—–-]\s*(?:PENDING|READY|IN_PROGRESS)\s*[—–-]\s*(.+?)(?:\.\s*Plan:\s*(.+?))?\.?$",
        line,
    )
    if match:
        title = match.group(1).strip()
        description = match.group(2).strip()
        plan_path = extract_plan_path_from_bullet(line)
        work_item = f"{title} - {description}"
        if await _check_task_available_safe(project_root, title):
            return (work_item, plan_path)
        logger.debug("Skipping locked task: %s (locked by another session)", title)
        return (None, None)
    title_match = re.match(r"^-\s*\*\*(.+?)\*\*", line)
    if title_match:
        title = title_match.group(1).strip()
        if await _check_task_available_safe(project_root, title):
            return (title, None)
        logger.debug("Skipping locked task: %s (locked by another session)", title)
    return (None, None)


async def extract_next_work_item(
    roadmap_content: str,
    project_root: Path | None = None,
    *,
    plan_slug: str | None = None,
) -> tuple[str | None, str | None]:
    """Use Do order for registered plans and retain standalone roadmap hints."""
    if project_root:
        rows = await asyncio.to_thread(
            registered_work_items, project_root, roadmap_content
        )
        if rows is not None:
            for entry, path in rows:
                if plan_slug is not None and Path(path).stem != plan_slug:
                    continue
                title, _ = await _process_pending_line(entry, project_root)
                if title:
                    return (title, path)
            return (None, None)
    if plan_slug is not None:
        return (None, None)
    return await _standalone_hint(roadmap_content, project_root)


async def _standalone_hint(
    roadmap_content: str, project_root: Path | None
) -> tuple[str | None, str | None]:
    sections = parse_roadmap_sections(roadmap_content)
    lines = roadmap_content.split("\n")
    for section_id in ["blockers", "active_work", "future", "pending"]:
        if section_id not in sections:
            continue
        section_start, section_end = sections[section_id]
        for i in range(section_start + 1, section_end + 1):
            if i >= len(lines):
                break
            line = lines[i].strip()
            if line.startswith("- **") and ("PENDING" in line or "READY" in line):
                work_item, plan_path = await _process_pending_line(line, project_root)
                if work_item:
                    return (work_item, plan_path)
    return (None, None)


async def get_git_status(project_root: Path) -> GitStatusSummary | None:
    """Get git status summary. Returns GitStatusSummary or None if git unavailable."""
    if not (project_root / ".git").exists():
        return None
    result = await run_git_command(["git", "status", "--porcelain"], cwd=project_root)
    if not result.success:
        return None
    modified_count = 0
    untracked_count = 0
    for line in result.stdout.strip().split("\n"):
        if not line.strip():
            continue
        status = line[:2]
        if status == "??":
            untracked_count += 1
        elif status[0] in "MAD" or status[1] in "MAD":
            modified_count += 1
    return GitStatusSummary(
        has_uncommitted_changes=modified_count > 0 or untracked_count > 0,
        modified_files_count=modified_count,
        untracked_files_count=untracked_count,
    )


async def _session_start_success_result(
    brief: SessionBrief,
    managers_dict: ManagersDict,
) -> SessionStartResult:
    """Build SessionStartResult with token count from brief."""
    tc: TokenCounter = await get_manager(managers_dict, "tokens", TokenCounter)
    return SessionStartResult(
        status=ToolResultStatus.SUCCESS,
        brief=brief,
        token_count=tc.count_tokens(brief.model_dump_json()),
    )


async def _get_session_optional_context(
    roadmap_content: str, project_root: Path, plan_slug: str | None = None
) -> tuple[GitStatusSummary | None, str | None, str | None]:
    """Get git status and next work item; return (git_status, next_work_item, plan_path)."""
    try:
        git_status = await get_git_status(project_root)
    except Exception as e:  # pragma: no cover - exercised indirectly via tools
        logger.debug("get_git_status failed in session_start: %s", e)
        git_status = None
    try:
        next_work_item, next_work_plan_path = await extract_next_work_item(
            roadmap_content, project_root, plan_slug=plan_slug
        )
    except Exception as e:  # pragma: no cover - exercised indirectly via tools
        logger.debug("extract_next_work_item failed in session_start: %s", e)
        next_work_item, next_work_plan_path = (None, None)
    return (git_status, next_work_item, next_work_plan_path)


async def _apply_session_goal_and_cap(
    brief: SessionBrief,
    project_root: Path,
    goal: str | None,
    plan_slug: str | None,
    blocked_files: list[str] | None,
) -> SessionBrief:
    merged = merge_session_goal_into_brief(
        brief, project_root, goal, plan_slug, blocked_files
    )
    merged = await merge_experience_recall_into_brief(merged, project_root)
    merged = merge_predictions_into_brief(merged, project_root)
    return cap_session_brief_payload(merged)


def _scan_handoff_incomplete_ids(project_root: Path) -> set[str]:
    from cortex.tools.session.pipeline_handoff_io import detect_incomplete_state

    session_root = get_cortex_path(project_root, CortexResourceType.SESSION)
    if not session_root.exists():
        return set()
    pipeline_ids: set[str] = set()
    for session_dir in session_root.iterdir():
        if not session_dir.is_dir():
            continue
        for pipeline_dir in session_dir.iterdir():
            if not pipeline_dir.is_dir():
                continue
            incomplete_phases = detect_incomplete_state(pipeline_dir)
            if incomplete_phases:
                pipeline_ids.add(f"{session_dir.name}/{pipeline_dir.name}")
    return pipeline_ids


def scan_incomplete_pipeline_entries(project_root: Path) -> list[str]:
    """Merge handoff-file detection with experience-store frontier data.

    Entries are "{session}/{pipeline}" with ":{frontier_phase}" appended when
    the experience store knows where the interrupted run stopped. Runs still
    owned by a live sibling connection are omitted: the brief must not
    invite this session to resume a run another process is driving.
    """
    from cortex.experience.resume import scan_incomplete_runs
    from cortex.tools.session.pipeline_handoff_session import live_sibling_owner_ids

    live_owners = live_sibling_owner_ids(project_root)
    pipeline_ids = {
        entry
        for entry in _scan_handoff_incomplete_ids(project_root)
        if entry.split("/", 1)[0] not in live_owners
    }
    frontier_phases: dict[str, str] = {}
    for run in scan_incomplete_runs(project_root):
        if not run.owner or run.owner in live_owners:
            continue
        run_id = f"{run.owner}/{run.pipeline}"
        pipeline_ids.add(run_id)
        if run.frontier_phase:
            frontier_phases[run_id] = run.frontier_phase
    return [
        f"{run_id}:{frontier_phases[run_id]}" if run_id in frontier_phases else run_id
        for run_id in sorted(pipeline_ids)
    ]


def _brief_with_incomplete_pipelines(
    brief: SessionBrief,
    project_root: Path,
) -> SessionBrief:
    return brief.model_copy(
        update={"incomplete_pipelines": scan_incomplete_pipeline_entries(project_root)}
    )


async def _assemble_capped_brief_from_context(
    act: str,
    rdm: str,
    fs_manager: FileSystemManager,
    managers: ManagersDict,
    project_root: Path,
    mcp_healthy: bool,
    mcp_health_message: str | None,
    git_status: GitStatusSummary | None,
    next_work_item: str | None,
    next_work_plan_path: str | None,
    goal: str | None,
    plan_slug: str | None,
    blocked_files: list[str] | None,
) -> SessionBrief:
    brief = await build_session_brief(
        act,
        managers,
        project_root,
        fs_manager,
        git_status=git_status,
        next_work_item=next_work_item,
        next_work_plan_path=next_work_plan_path,
        mcp_healthy=mcp_healthy,
        mcp_health_message=mcp_health_message,
        roadmap_content=rdm,
    )
    return await _apply_session_goal_and_cap(
        brief, project_root, goal, plan_slug, blocked_files
    )


async def _build_capped_brief_from_memory(
    act: str,
    rdm: str,
    fs_manager: FileSystemManager,
    managers: ManagersDict,
    project_root: Path,
    mcp_healthy: bool,
    mcp_health_message: str | None,
    goal: str | None,
    plan_slug: str | None,
    blocked_files: list[str] | None,
) -> SessionBrief:
    git_status, next_work_item, next_work_plan_path = (
        await _get_session_optional_context(rdm, project_root, plan_slug)
    )
    brief = await _assemble_capped_brief_from_context(
        act,
        rdm,
        fs_manager,
        managers,
        project_root,
        mcp_healthy,
        mcp_health_message,
        git_status,
        next_work_item,
        next_work_plan_path,
        goal,
        plan_slug,
        blocked_files,
    )
    return _brief_with_incomplete_pipelines(brief, project_root)


async def _load_and_build_brief(
    fs_manager: FileSystemManager,
    managers: ManagersDict,
    project_root: Path,
    mcp_healthy: bool,
    mcp_health_message: str | None,
    goal: str | None = None,
    plan_slug: str | None = None,
    blocked_files: list[str] | None = None,
) -> SessionStartResultUnion:
    """Load memory bank files, build brief, return success result or error."""
    memory_bank_result = await load_memory_bank_files(fs_manager)
    if isinstance(memory_bank_result, SessionStartErrorResult):
        return memory_bank_result
    act, rdm = memory_bank_result
    capped = await _build_capped_brief_from_memory(
        act,
        rdm,
        fs_manager,
        managers,
        project_root,
        mcp_healthy,
        mcp_health_message,
        goal,
        plan_slug,
        blocked_files,
    )
    return await _session_start_success_result(capped, managers)


async def _load_brief_and_return_result(
    fs_manager: FileSystemManager,
    managers: ManagersDict,
    project_root: Path,
    mcp_healthy: bool,
    mcp_health_message: str | None,
    goal: str | None = None,
    plan_slug: str | None = None,
    blocked_files: list[str] | None = None,
) -> SessionStartResultUnion:
    """Load memory bank, build brief, return result or error."""
    try:
        return await _load_and_build_brief(
            fs_manager,
            managers,
            project_root,
            mcp_healthy,
            mcp_health_message,
            goal,
            plan_slug,
            blocked_files,
        )
    except Exception as e:
        logger.exception("Error in session_start")
        return SessionStartErrorResult(
            status=ToolResultStatus.ERROR,
            error=f"Failed to generate session brief: {str(e)}",
        )


async def session_start_impl(
    task_description: str | None,
    project_root: Path,
    managers: ManagersDict,
    goal: str | None = None,
    plan_slug: str | None = None,
    blocked_files: list[str] | None = None,
) -> SessionStartResultUnion:
    fs_manager: FileSystemManager = await get_manager(managers, "fs", FileSystemManager)
    # Import inside function so tests patching cortex.tools.session.health work
    # as expected without relying on re-importing this module.
    from cortex.tools.session import health as session_health

    mcp_healthy, mcp_health_message = await session_health.get_mcp_health_status()
    result = await _load_brief_and_return_result(
        fs_manager,
        managers,
        project_root,
        mcp_healthy,
        mcp_health_message,
        goal,
        plan_slug,
        blocked_files,
    )
    if (
        isinstance(result, SessionStartResult)
        and result.status == ToolResultStatus.SUCCESS
    ):
        _seed_session_start_context_telemetry(project_root, result.token_count)
        _record_session_start_spend(project_root, result.token_count)
        await _ensure_session_registered(project_root, goal, task_description)
    return result


async def _ensure_session_registered(
    project_root: Path, goal: str | None, task_description: str | None
) -> None:
    """Make this session visible to sibling sessions; never fail the brief."""
    from cortex.tools.session.registry import ensure_registered

    title = (goal or task_description or "Session orientation").strip()
    try:
        await ensure_registered(project_root, title)
    except Exception:
        logger.debug("Session registry upsert failed", exc_info=True)


# Internal; use session(operation="start") as MCP tool.
@ensure_usage_context
@mcp_tool_wrapper(timeout=MCP_TOOL_TIMEOUT_FAST)
async def session_start(
    task_description: str | None = None,
    goal: str | None = None,
    plan_slug: str | None = None,
    blocked_files: list[str] | None = None,
    ctx: MCPContext | None = None,
) -> str:
    """Session orientation brief (memory bank, roadmap, health, git, suggestions)."""
    await log_client(ctx, "info", "session_start: starting", logger_name=__name__)

    project_root: Path = await get_or_resolve_project_root(ctx)
    managers_raw = get_current_managers()
    if managers_raw is None:
        return SessionStartErrorResult(
            status=ToolResultStatus.ERROR,
            error="Managers not initialized",
        ).model_dump_json(exclude_none=True)
    managers = cast(ManagersDict, managers_raw)

    result = await session_start_impl(
        task_description,
        project_root,
        managers,
        goal=goal,
        plan_slug=plan_slug,
        blocked_files=blocked_files,
    )

    return _session_start_union_to_json(result)
