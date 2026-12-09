# Commit Pipeline Phases

Canonical phase definitions for the `/cortex/commit` pipeline.

## Overview

The commit pipeline is organized into four sequential phases. Each phase
has a clear scope, defined inputs and outputs, and explicit failure
semantics. The pipeline stops at the first phase that fails and
recommends targeted helper commands instead of attempting open-ended
debugging.

```text
Phase A          Phase B             Phase C              Phase D
Preflight  --->  Docs & Memory  ---> Git Operations  ---> Session
Checks           Bank Sync           & Commit              Analysis
```

## Phase A: Preflight Checks

**Scope**: Ensure the codebase is clean (no lint, type, format, quality
or test failures) before touching documentation or making commits.

**Pre-requisite**: Rules must be loaded (via `rules()` MCP tool or
direct file read) before any code-modifying step runs.

### Markdown links in ordered Commit

Commit checks relative Markdown file and directory targets against the staged
Git tree before running the ordinary Markdown linter. The check reads every
owned Markdown file in that tree, including unchanged files. A target added
to the same tree satisfies the check. Links into a submodule use its pinned
Git commit. URLs with a scheme, absolute paths and fragment-only links are
outside this relative file check.

### SwiftPM tests in ordered Commit

For test-only edits, the standalone quality gate and ordered Commit build
the tests and use the native Swift Testing inventory to run cases declared in
the changed files when it can verify their source paths and local changes.
Commit checks the exact staged tree. Shared helpers, fixtures, or uncertain
file associations expand execution to the affected targets or full suite.
The native runner accepts reviewed skips and blocks unexpected outcomes.
An established test-only selection requires no project-wide coverage.

For production changes, the ordered worker uses the SwiftPM dependency graph
to select affected targets when it can establish the impact. Fresh LLVM
coverage must cover at least 95% of the new and changed executable production
lines. A measured result below 95% blocks the commit and reports the uncovered
file paths and line numbers.

When the worker cannot establish which tests are affected or measure fresh
changed-line coverage, it requires the full suite. The default full-suite
threshold is 90% project-wide line coverage.

On Apple Silicon, projects can opt into the protected partitioned runner.
It builds the instrumented test binaries once. It runs only cases reviewed
for worker isolation in parallel, keeps the rest in an exclusive queue,
verifies the test inventory and outcomes, and merges fresh LLVM profiles.
Wrapped LLVM counters invalidate partitioned coverage. A failure preparing
the opted-in runner blocks the check. Other SwiftPM projects use the
standard runner.

Build Parity and staged-tree verification apply to both test scopes. The
worker reports the scope and coverage with its verdict.

### Phase A — Steps Included

| Step | Name | Agent | Description |
|------|------|-------|-------------|
| 0 | Fix Errors | error-fixer | Auto-fix lint and format errors |
| 0.5 | Quality Preflight | quality-checker | Fail-fast quality gate |
| 1 | Code Formatting | code-formatter | Format all source files |
| 1.5 | Markdown Linting | markdown-linter | Fix markdown lint errors |
| 2 | Type Checking | type-checker | Verify type safety (zero errors and warnings) |
| 3 | Code Quality | quality-checker | Lint, file sizes, function lengths |
| 4 | Test Execution | test-executor | Run tests; 100% pass rate and >=90% coverage |

### Phase A — Inputs

- Working tree with staged and unstaged changes.
- Loaded rules context (coding standards, testing standards).

### Phase A — Outputs

- Clean codebase: zero lint errors, zero type errors/warnings, zero
  quality violations, all tests passing with coverage >= 90%.
- Structured JSON results from `run_quality_gate()` (Phase A, zero-arg)
  for the bundled check categories.

### Phase A — Failure Semantics

- **Any check fails**: Stop the pipeline. Do not proceed to Phase B.
- **Recommended recovery**: Use targeted helper commands such as
  `/cortex/fix_tests`, `/cortex/fix_quality`, or the
  `autofix()` MCP tool to resolve specific failures, then
  re-run `/cortex/commit`.
- **Zero-errors policy**: Pre-existing errors are not acceptable.
  Every error (new or old) must be fixed before the pipeline can
  advance.

### Phase A — Execution Order

Steps 0 through 4 run **strictly sequentially**. Each step depends on
the previous step completing successfully (e.g., formatting must happen
before type checking, quality must pass before tests run).

### Context loading for commit pipeline

When running the commit pipeline, use targeted memory-bank context to
reduce token usage (about 40–60%) while keeping behavior effective:

- **Essential files** (always load): `activeContext.md`, `roadmap.md`,
  `progress.md`
- **Optional files** (only if task-specific): `techContext.md`,
  `systemPatterns.md`, `productContext.md`, `projectBrief.md`
- **Token budget**: 3000–4000 tokens for commit-pipeline workflow tasks

Use `load_context()` with a commit-pipeline task description and this
budget; the tool selects the essential files. See the commit prompt
Pre-Action Checklist for the canonical checklist.

---

## Phase B: Documentation and Memory Bank Sync

**Scope**: Ensure all memory bank files, roadmap, plans, and timestamps
are up-to-date and internally consistent before committing.

### Phase B — Steps Included

| Step | Name | Agent | Description |
|------|------|-------|-------------|
| 5 | Memory Bank Updates | memory-bank-updater | Update activeContext, progress, roadmap |
| 6 | Roadmap Updates | memory-bank-updater | Update roadmap with completed items |
| 7 | Plan Archiving | plan-archiver | Archive completed plans |
| 8 | Archive Validation | plan-archiver | Verify no completed plans remain unarchived |
| 9 | Timestamp Validation | timestamp-validator | Verify YYYY-MM-DD timestamp format |
| 10 | State Verification | (orchestration) | Verify roadmap = future work, activeContext = completed work |

Work-entry timestamps accept `YYYY-MM-DD` and `YYYY-MM-DDTHH:MM` only.
Ordinary prose may preserve complete calendar-valid provenance timestamps with
seconds, fractional seconds, UTC offsets, `Z`, or an explicit `UTC` suffix, using
`T` or a space separator. Invalid calendar dates, times and offsets still fail.
Prose UTC windows may use `YYYY-MM-DD HH:MM-HH:MMZ` (or a `UTC` suffix);
both endpoints must be valid. A smaller end clock means the following UTC day.
A `Z` suffix may mark both endpoints; a trailing colon after `Z` is prose
punctuation. A `T`-separated
timestamp with a malformed offset is not reinterpreted as a time range.
Paired UTC clocks may use `YYYY-MM-DD HH:MMZ/HH:MMZ`; both must be valid.
Filename-safe `YYYY-MM-DDTHH-MM` run identifiers are recognized only in explicit
analysis, pipeline, run, session or artifact prose, never as work-entry metadata.
Non-standard date citations remain errors.
Slash/hyphen numeric triplets need a calendar signal: a three/four-digit year,
a month-sized leading field, or two day-sized leading fields (including malformed
dates). Inventory counts such as `21/34/43` lack that signal and are not dates.
Explicit quantity units (`bp`, `bps`, or basis points) identify numeric grids,
not dates. Identifier/path boundaries are preserved. The current-year ±1 typo check applies
to work-entry timestamps, not historical dates cited in prose.

### Phase B — Inputs

- Clean codebase from Phase A (all checks passing).
- Current memory bank file contents (read via `manage_file()`).

### Phase B — Outputs

- Updated memory bank files reflecting current session work.
- All completed plans archived to correct directories.
- Timestamps validated.
- Roadmap and activeContext in consistent state (no overlap).

### Phase B — Failure Semantics

- **Timestamp violations**: Block commit; fix timestamps and re-validate.
- **Unarchived completed plans**: Block commit; archive plans first.
- **State inconsistency (roadmap/activeContext overlap)**: Fix inline
  by moving completed items from roadmap to activeContext, then proceed.
- **Memory bank write errors**: Block commit; investigate MCP tool
  health.

### Phase B — Execution Order

Steps 5-8 run **strictly sequentially** (they modify shared files).

Steps 9, 10, and 11 (Phase C) form a **parallel validation block**:
they are logically independent (read-only validators plus submodule
handling) and may run concurrently when the platform supports it. All
three must complete before Phase C's final gate (Step 12).

### Safe Update Tools

Memory bank updates use dedicated safe-update MCP tools to avoid
corruption from full-content writes:

- `remove_roadmap_entry()` for removing completed roadmap bullets.
- `update_memory_bank(operation="progress_append", ...)` for adding progress entries.
- `update_memory_bank(operation="active_context_append", ...)` for adding completed work entries.
- `complete_plan()` for combined roadmap removal, progress/activeContext
  update, and plan archival.

---

## Phase C: Submodule and Git Operations

**Scope**: Handle Synapse submodule state, run a final sanity check
(re-verification of all code quality), then commit and push.

### Phase C — Steps Included

| Step | Name | Agent | Description |
|------|------|-------|-------------|
| 11 | Submodule Handling | (orchestration) | Commit and push Synapse submodule changes |
| 12 | Final Validation Gate | (orchestration) | Mandatory re-verification of all checks |
| 13 | Commit Creation | (orchestration) | Stage changes, generate message, git commit |
| 14 | Push Branch | (orchestration) | Push to remote |

### Step 12 Sub-steps

The final validation gate re-runs all checks to catch issues introduced
during Phase B (documentation updates, new files, code changes):

| Sub-step | Check | Tool call / orchestration |
|----------|-------|---------------------------|
| 12.0 | Markdown re-validation | `fix_markdown_lint(include_untracked_markdown=True)` |
| 12.1–12.7 | Format through tests with coverage | `pipeline_handoff(write_task, checks, {"force_fresh": true})` then `run_quality_gate()` (zero-arg Phase A re-run with cache cleared, inheriting the project's timeout or the 900-second global default). Explicit selected-test runs carry their filter and do not certify full-suite coverage. Individual checks run inside that gate; when MCP is unavailable, use the commit prompt's shell/script fallbacks per sub-step (Black for 12.1; no test fallback for 12.7). |
| 12.5 | Markdown lint (within Step 12) | `fix_markdown_lint(include_untracked_markdown=True)` (may run inside or adjacent to the gate per prompt) |

**Step 12.1 fallback (CI parity)**: If MCP is unavailable, Step 12.1 fallback
MUST use the same formatter as CI. The Code Quality workflow uses **Black**
(`uv run black --check src/ tests/`). Use Synapse scripts
`fix_formatting.py` then `check_formatting.py` (they use Black), or
`uv run black src/ tests/` then `uv run black --check src/ tests/`. Do NOT
use `ruff format` as a substitute—it is not CI-equivalent and causes the
quality gate to fail.

### Phase C — Inputs

- Updated memory bank and documentation from Phase B.
- Synapse submodule state.

### Phase C — Outputs

- Git commit containing all changes (including submodule pointer update).
- Changes pushed to remote.

### Phase C — Failure Semantics

- **Submodule has uncommitted changes after Step 11**: Block commit.
- **Any Step 12 check fails**: Block commit. Fix issues, re-run Step 12
  from the beginning. Any code change during Step 12 requires re-running
  format and quality checks.
- **Step 12 is MANDATORY**: Cannot be skipped, bypassed, or assumed
  to have passed. Step 12.7 (tests with coverage) has no fallback—if
  it fails (e.g. MCP connection closed), commit must be blocked; Phase A
  results are not sufficient.
- **Zero-errors policy applies**: All checks in Step 12 use the same
  zero-errors tolerance as Phase A.
- **CI parity**: Step 12.7 runs the same test scope and coverage
  threshold as the Code Quality workflow (`.github/workflows/quality.yml`).
  Requiring that workflow as a status check for merge prevents pushes that
  fail the quality gate from being merged.

### Phase C — Execution Order

Step 11 runs after the parallel block (Steps 9-10-11) completes.
Steps 12.0 through 12.7 run **strictly sequentially** within Step 12.
Steps 13 and 14 run sequentially after Step 12 passes.

### Git Write Preconditions

Before `git add`, `git commit`, or `git push`:

1. User explicitly requested commit (via `/cortex/commit`).
2. All validation gates (Steps 0-12) passed.
3. Step 12.2 type check was executed and returned success with 0 errors.
4. Step 12.7 (tests with coverage) was executed and passed in this run
   (not assumed from Phase A). See [Quality gate failed on push](../guides/troubleshooting.md#quality-gate-failed-on-push-tests-or-coverage) if CI fails after push.

---

## Phase D: Session Analysis

**Scope**: Run end-of-session analysis after a successful commit.

The Analyze (End of Session) prompt (`analyze.md`) uses a lightweight phase model: (1) Context & rules load — memory bank and rules via `manage_file()` and `rules()`; (2) Analysis & insights — `analyze(target="context")`, session data, usage stats; (3) Outputs & plans — write report to reviews directory (path from `get_structure_info()`), optionally run Create Plan for improvement recommendations. Paths resolved via Cortex MCP; no hardcoded `.cortex/` paths.

### Phase D — Steps Included

| Step | Name | Agent | Description |
|------|------|-------|-------------|
| 15 | Analyze | (orchestration) | Run Analyze (End of Session) prompt |

### Phase D — Inputs

- Successful commit and push from Phase C.

### Phase D — Outputs

- Context effectiveness analysis saved to reviews directory.
- Optional improvements plan created if patterns detected.

### Phase D — Failure Semantics

- **Analysis failure**: Non-blocking for the commit (commit already
  succeeded). Log the error and report to user.

### Phase D — Execution Order

Runs only after Phase C completes successfully (commit created and
pushed).

---

## Step-to-Phase Mapping

Complete mapping of every existing commit step to its canonical phase:

| Step | Phase | Category |
|------|-------|----------|
| Pre-Step: Load Rules | A (prerequisite) | Rules context |
| 0: Fix Errors | A | Code fixes |
| 0.5: Quality Preflight | A | Code quality |
| 1: Code Formatting | A | Code formatting |
| 1.5: Markdown Linting | A | Documentation quality |
| 2: Type Checking | A | Type safety |
| 3: Code Quality | A | Code quality |
| 4: Test Execution | A | Testing |
| 5: Memory Bank Updates | B | Documentation sync |
| 6: Roadmap Updates | B | Documentation sync |
| 7: Plan Archiving | B | Plan management |
| 8: Archive Validation | B | Plan management |
| 9: Timestamp Validation | B | Validation |
| 10: State Verification | B | Validation |
| 11: Submodule Handling | C | Git operations |
| 12: Final Validation Gate | C | Re-verification |
| 13: Commit Creation | C | Git operations |
| 14: Push Branch | C | Git operations |
| 15: Analyze | D | Session analysis |

---

## Invariants Preserved

The following invariants from the current pipeline are preserved across
all phases:

1. **Zero-errors policy**: Any error (lint, type, format, quality, test)
   blocks the commit. No exceptions for pre-existing errors.
2. **Coverage threshold**: Tests must achieve >= 90% coverage.
3. **Memory bank contracts**: activeContext = completed work only;
   roadmap = future/upcoming work only; no overlap.
4. **Submodule cleanliness**: Synapse submodule must be clean (committed
   and pushed) before parent commit.
5. **Final gate is mandatory**: Step 12 cannot be skipped; it catches
   issues introduced during Phases A-B.
6. **Sequential state-changing steps**: Steps 0-8 and 12-14 are strictly
   sequential. Steps 9-11 may run in parallel (read-only validators plus
   submodule handling).
7. **User-initiated only**: Commits and pushes only happen when
   explicitly requested via `/cortex/commit`.
8. **Only healthy commits**: A commit is allowed only when Step 12
   passed in full via MCP or via CI-equivalent fallbacks (e.g. Black for
   format, not ruff format). If Step 12 was completed using non-CI-equivalent
   commands (e.g. ruff format for 12.1), the pipeline must block commit so
   that the quality gate does not fail on push.

---

## Dirty-State Optimization (Phase 89)

Phase A records a fingerprint of source file state (staged, modified,
and untracked files with source extensions). Step 12 checks can use
`skip_if_clean=True` to skip redundant re-runs when no source files
changed between phases.

### How It Works

1. After Phase A completes, `PipelineDirtyTracker` records a SHA-256
   hash of all source-file git entries (staged, modified, untracked).
2. When Step 12 runs Phase A checks with `skip_if_clean=True` on eligible steps,
   the worker recomputes the current hash and compares.
3. If hashes match (no source changes), the check returns a skip result
   without running the actual check.
4. If hashes differ, the full check runs normally.

### Source vs Non-Source Extensions

- **Source** (invalidate fingerprint): `.py`, `.ts`, `.tsx`, `.js`,
  `.jsx`, `.rs`, `.go`, `.java`, `.swift`, `.kt`
- **Non-source** (do NOT invalidate): `.md`, `.json`, `.yaml`, `.toml`,
  `.txt`, `.cfg`, `.ini`, `.mdc`

### Checks That Can Be Skipped

| Check | Skippable | Reason |
|-------|-----------|--------|
| `type_check` | Yes | Only source files affect type checking |
| `tests` | Yes | Only source/test files affect test results |
| `format` | Yes | Only source files need formatting |
| `quality` | Yes | Only source files have size/length limits |
| `test_naming` | No | Always re-runs (convention check) |
| `markdown_lint` | No | Always re-runs (docs may change) |

### Safety Guarantees

- **Conservative**: Only skips when source hash is identical.
- **Fail-open**: If fingerprint computation fails, checks run normally.
- **Phase A failure**: Tracker is inactive when Phase A fails, so all
  checks run normally.

---

## Future Work (Steps 2-6 of This Plan)

This document serves as the foundation for subsequent plan steps:

- **Step 2**: Phase-level MCP tools are available as zero-arg entrypoints
  (`run_quality_gate`, `run_docs_gate`); keep
  prompts aligned with those names as the bridge-safe surface.
- **Step 3**: Refactor `/cortex/commit` prompt to orchestrate phase
  tools instead of micromanaging individual checks.
- **Step 4**: Add focused helper commands for common failure modes
  (`/cortex/fix_tests`, `/cortex/fix_quality`, `/cortex/docs_sync`).
- **Step 5**: Slim and centralize rules to reduce prompt size.
- **Step 6**: Update existing session-optimization plans and AGENTS.
