# End-to-End Workflows

This guide documents common workflows as sequences of Cortex MCP tool calls, with example inputs/outputs, decision points, and error recovery.

## FastMCP v3 tool-compat flags

Tool-only clients can opt into resource/prompt wrappers in `.cortex/config/optimization.json`:

- `tool_compat.expose_resources_as_tools` (default `false`) enables `ResourcesAsTools`.
- `tool_compat.expose_prompts_as_tools` (default `false`) enables `PromptsAsTools`.

Keep both off for standard MCP clients to avoid unnecessary tool-list expansion.

## 1. New Project Setup Workflow

**Goal:** Initialize a project with Cortex, configure it, create the memory bank, and validate.

**Tool sequence:**

1. **session_start** (optional) – Get orientation and confirm MCP is healthy.

   ```json
   {"task_description": null}
   ```

   **Example output:** `mcp_healthy: true`, `current_focus`, `next_work_item`, `git_status`.

2. **initialize_memory_bank** – Create `.cortex/memory-bank/` and core files.

   **Parameters:** None (project root resolved internally).

   **Example output:** `status: "success"`, `files_created`, `total_files: 7`.

3. **configure** – Set validation, optimization, or other options if needed.

   **Parameters:** `updates` (object with config keys to merge).

4. **validate** – Check structure and content.

   **Parameters:** `check_type`: `"structure"` or `"schema"` or `"timestamps"` etc.

   **Example output:** `valid: true` or list of violations.

**Decision points:**

- If `session_start` returns `mcp_healthy: false`, stop and reconnect MCP.
- If `initialize_memory_bank` returns `already_initialized`, skip to configure/validate.
- If `validate` reports violations, fix via `manage_file` or config, then re-run validate.

**Error recovery:**

- Initialization failure: check path permissions and disk space; retry from project root.
- Validation failures: address reported files/sections, then re-validate.

---

## 2. Session Lifecycle Workflow

**Goal:** Start a session, load context, do work, optionally compact, and hand off.

**Tool sequence:**

1. **session_start** – Get brief and next work item.

   ```json
   {"task_description": "Implement feature X"}
   ```

   **Example output:** `next_work_item`, `next_work_plan_path`, `health`, `session_suggestions`.

2. **load_context** – Load memory bank content for the task.

   ```json
   {
     "task_description": "Implement feature X",
     "token_budget": 10000,
     "depth": "metadata_only"
   }
   ```

   **Example output:** `file_names`, `total_tokens`, optional section content. Then use **manage_file** with `sections=[...]` to drill into specific sections.

3. **Work** – Use **manage_file**, **rules**, **`run_quality_gate()`** (and related zero-arg quality tools), and other tools as needed.

4. **compact_session** (end of session) – Summarize progress and create handoff.

   **Parameters:** `summary` (optional). Writes handoff to `.cortex/.cache/session/last_handoff.json`.

5. Next session: **session_start** loads the handoff automatically for continuity.

**Decision points:**

- If `depth="metadata_only"`, follow with **manage_file**(`operation="read"`, `sections=[...]`) for full content where needed.
- If token budget is tight, use smaller `token_budget` or `strategy="progressive"`.

**Error recovery:**

- Connection closed during long **load_context**: retry once; reduce budget or scope if needed.
- Handoff missing: run **compact_session** again or proceed without handoff.

---

## 3. Code Quality Workflow

**Goal** — Resolve the requested quality, test, coverage, or documentation issue.

Use Cortex Fix to verify the working inputs with `run_quality_gate()`.
The requested scope determines which checks run. Markdown-only work uses
Cortex rumdl and applicable docs validation without a build or test suite.
Source scopes run independent formatting, lint, Markdown, and structural checks
before applicable documentation checks, type and build checks, and the full suite.

Submodule-first routing applies when submodules have local changes. Use the
Fix input probe, or inspect the checkout with `git submodule foreach` for an
equivalent read-only diagnosis. Bind each dirty submodule and run its Fix loop
first. Keep its local changes and preserve the requested scope.

When `status` is `running`, poll the same job on the same native MCP
connection. Stop on the first terminal blocking check. Repair the one
diagnostic with the appropriate agent and restart all applicable checks after
confirming the working inputs changed. The agent does not run a second gate.
Stop after repeated inputs, an unrepairable blocker, or max 3 attempts. Fix
leaves staging, commit creation, and publication outside its scope.

Apply these integrity NO-GO safeguards while repairing:

- Never introduce duplicate function/class definitions.
- Never use `TYPE_CHECKING` workarounds or introduce circular imports.
- Never leave syntax-invalid Python.
- Post-fix validation for changed Python modules uses the project interpreter.
  Check syntax with `.venv/bin/python -m py_compile <module_path>` and test
  importability with `PYTHONPATH=src .venv/bin/python -c "import <module_import_path>"`.
  Using any other interpreter is a critical error.
- If an attempt introduces regressions, roll back that attempt and preserve
  unrelated work.

For coverage below threshold with zero failing tests, `@fix-coverage` uses
`coverage_gaps` and the measured test result supplied by the coordinator.
Coverage repair is available through the all and coverage targets. Standalone
quality and tests report the coverage blocker without expanding their repair scope.
Report measured `final_coverage`, `coverage_delta`, and `tests_added` where
applicable, or a concrete `blocker_reason`. Record the effective threshold from
the verified worker. A missing measurement does not establish coverage success.

---

## 4. Refactoring Workflow

**Goal:** Analyze patterns, get refactoring suggestions, execute safely, and validate.

**Tool sequence:**

1. **load_context** – Load relevant memory bank and code context.

2. **analyze_memory_bank** or **suggest_refactoring** – Get consolidation/splitting/reorganization suggestions.

   **Example:** **suggest_refactoring** with `refactoring_type`: `"consolidation"` or `"splitting"`.

   **Example output:** List of suggestions with file/function targets and confidence.

3. **apply_refactoring** – Execute one or more suggestions (with rollback support).

   **Parameters:** `suggestions` (from previous step), optional `dry_run`.

4. **`run_quality_gate()`** – Ensure no regressions (Phase A bundle includes type, quality, tests).

5. **validate** – Optional structure or roadmap sync check.

**Decision points:**

- If **suggest_refactoring** returns no suggestions, adjust scope or thresholds.
- If **apply_refactoring** reports partial failure, use rollback or fix manually and re-validate.

**Error recovery:**

- Rollback on failure: use **rollback_refactoring** or restore from version history if available.
- Type/quality regressions: fix and re-run checks before committing.

---

## 5. Plan Management Workflow

**Goal:** Create a plan, update progress, and archive completed plans.

**Tool sequence:**

1. **create_plan** (or use plan prompt) – Create a new plan file under `.cortex/plans/`.

   **Parameters:** Title, steps, optional priority. Plan file path returned.

2. **register_plan_in_roadmap** – Add the plan to the roadmap so implement/commit can pick it up.

   **Parameters:** `plan_path` or equivalent.

3. **Work** – Implement steps; use **manage_file** to update the plan file (mark steps done).

4. **complete_plan** – When the plan is done: remove from roadmap, append to progress and activeContext, and archive the plan file.

   **Parameters:** `plan_title`, `summary`, `completion_date`, `progress_entry`, `plan_file_name`.

   **Example output:** Roadmap entry removed, progress/activeContext updated, plan moved to archive.

5. **validate_links** – Ensure memory bank and roadmap links still point to the correct (archived) plan paths.

**Decision points:**

- If the plan is not yet complete, update the plan file with status and leave in `.cortex/plans/`.
- If **plan(operation="complete")** is unavailable, use **update_memory_bank(operation="roadmap_remove")**, **update_memory_bank(operation="progress_append")**, **update_memory_bank(operation="active_context_append")**, then run the plan-archiver steps manually.

**Error recovery:**

- Broken links after archive: run **validate_links** and fix links via **manage_file** to roadmap/activeContext.
- Duplicate plan in root: ensure plan-archiver moved the file; delete duplicate if present.
