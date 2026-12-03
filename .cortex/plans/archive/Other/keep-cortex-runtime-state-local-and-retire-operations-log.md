---
title: "Keep Cortex runtime state local and retire the operations log"
component: "Cortex/Runtime State"
work_type: fix
status: DONE
priority: Medium
created: 2026-12-03
depends_on: []
acceptance: 1
acceptance_baseline: 927f4a1bbbe939a6629042705b75e3bef93bae5ec443cc3b53dec8c3ca12412c
---

## Goal

Make Cortex runtime state local by default in every connected project, without
requiring project owners to configure Git. Remove the Markdown operations log
from normal Cortex workflows.

## Context

The session history and timeline SQLite stores are runtime state, not project
source. Tracking their changing contents causes noisy diffs and can block a
fast-forward on another machine. The Markdown operations log duplicates
operational traces and is not a source of truth for plans, project history
or commit verification.

## Scope

- Cortex core and the installation or upgrade path used by Synapse. Do not
  implement project-specific exceptions or require manual ignore entries.
- Keep the temporal timeline and experience recall and resume functional.
- Do not purge Git history, delete users' existing data, or change runtime
  recording in consumer projects as part of writing this plan.

## Implementation Steps

1. Centralize runtime paths. Put both SQLite stores and their sidecars in
   a project-scoped, Git-invisible local state location from the first Cortex
   launch. Resolve real Git metadata safely, with explicit support for normal
   checkouts and a safe outcome when there is no Git repository.
2. Implement an idempotent migration for legacy paths. Preserve the two
   stores, SQLite consistency and outstanding resume information across
   upgrades and interruptions. If both old and new stores exist or a writer
   is active, keep both and defer safely rather than overwriting either.
   Stop writing all legacy paths. Detect tracked legacy paths and provide
   a scoped Cortex cleanup in an authorized migration or commit. Do not
   silently stage deletions, change unrelated index entries or rewrite
   remote history just because Cortex starts.
3. Remove automatic creation and append of the Markdown operations log,
   including plan, quality gate, fix and explicit legacy log-write hooks.
   Keep old logs readable if present; do not delete them. Keep tool results,
   diagnostics, run receipts, recovery WAL and actual project documents.
   Make obsolete log-write calls degrade safely and update shipped guidance.
4. Test through real Cortex MCP entry points as well as unit tests. Cover
   startup migration, standalone plan operations, full gate and commit,
   reopening the timeline, experience recall and resuming an interrupted run.

## Acceptance Criteria

- [ ] In clean Swift and Python Git repositories with no preconfigured
  Cortex Git rules, first launch and representative workflows create no
  tracked, untracked or stageable runtime database or SQLite sidecar files.
- [ ] In a legacy checkout with local database changes and real history,
  upgrade preserves database integrity and records, resume and timeline work,
  and repeated launches do not modify tracked legacy files. A Cortex-owned
  migration can untrack only the known legacy paths when authorized and
  leaves unrelated content and local history unchanged.
- [ ] Plan registration and completion, lint and fix, and the real commit
  pipeline neither create nor update the Markdown operations log. Existing
  logs remain unchanged and old callers fail safely, without reviving it.
- [ ] Cortex can run from a non-Git directory without editing unrelated
  state. Two different projects cannot read one another's stored data.
- [ ] The regression fixture proves that independently changing local state
  cannot prevent a normal fast-forward after legacy cleanup. Exact staged
  candidate protection, plan and roadmap bookkeeping and repair receipts
  continue working.

## Testing Strategy

Use isolated ordinary Git fixtures, including two checkouts of one repo and a
legacy database with retained run and timeline data. Inspect exact index and
worktree status, verify SQLite integrity and preserved records, and exercise
real Cortex session and plan entry points without production side effects.

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._

### 2026-12-03T17:40:39Z — agent

## Acceptance criteria added

- [required] clean-project-runtime | Keep runtime databases and SQLite sidecars out of Git from first launch in clean Swift and Python projects with default Git settings | Exercise first launch and representative Cortex workflows in temporary Swift and Python Git fixtures and check tracked, untracked and stageable paths | No runtime database or sidecar appears in any Git path inspection
- [required] legacy-migration | Preserve both legacy SQLite stores, timeline and resume data, and scope authorized untracking to known legacy paths | Exercise upgrade, repeated launch, migration conflicts, active writers and authorized cleanup in a legacy Git fixture with real history | Database integrity and records are preserved, timeline and resume work, legacy files stop changing, and untracking preserves unrelated index entries and history
- [required] operations-log-retirement | Retire operations-log writes and preserve existing logs | Exercise real MCP plan registration and completion, lint and fix, commit verification and a legacy log-write caller | No operation creates or changes the Markdown operations log, existing logs remain readable, and legacy calls degrade safely
- [required] project-state-isolation | Keep non-Git directories safe and isolate runtime state between projects | Exercise distinct temporary projects and a non-Git directory through Cortex startup and state reads | Each project sees only its own records and non-Git startup leaves unrelated state untouched
- [required] fast-forward-and-verification | Preserve Git fast-forward behavior and commit-verification contracts | Use a local Git fixture to advance an independent copy after authorized cleanup while its local runtime state changes, and exercise exact staged-candidate checks, plan bookkeeping and repair receipts | Fast-forward succeeds and staged candidate protection, plan and roadmap bookkeeping and repair receipts still work

## Reason

Encode all five existing plan acceptance checks in Cortex's required structured format before executing the plan.

## Success Criteria

- [required] clean-project-runtime | Keep runtime databases and SQLite sidecars out of Git from first launch in clean Swift and Python projects with default Git settings | Exercise first launch and representative Cortex workflows in temporary Swift and Python Git fixtures and check tracked, untracked and stageable paths | No runtime database or sidecar appears in any Git path inspection | pass | Fresh Python and Swift MCP fixtures created SQLite stores under Git metadata. Index, untracked and dry-run staging probes found no database paths or sidecars. | [MCP project fixture](../../../../tests/integration/test_runtime_state_protocol.py)
- [required] legacy-migration | Preserve both legacy SQLite stores, timeline and resume data, and scope authorized untracking to known legacy paths | Exercise upgrade, repeated launch, migration conflicts, active writers and authorized cleanup in a legacy Git fixture with real history | Database integrity and records are preserved, timeline and resume work, legacy files stop changing, and untracking preserves unrelated index entries and history | pass | Dirty tracked SQLite retained its local records and original bytes. WAL and hot rollback snapshots passed integrity checks, active writers deferred, and scoped cleanup preserved unrelated staging and Git history. | [SQLite migration tests](../../../../tests/unit/test_runtime_state.py)
- [required] operations-log-retirement | Retire operations-log writes and preserve existing logs | Exercise real MCP plan registration and completion, lint and fix, commit verification and a legacy log-write caller | No operation creates or changes the Markdown operations log, existing logs remain readable, and legacy calls degrade safely | pass | Real MCP registration, completion, autofix, ordered verification and an exact-tree commit preserved the log byte for byte. The legacy log call returned a structured retirement error. | [Ordered commit witness](/private/tmp/cortex-runtime-ordered-witness.log)
- [required] project-state-isolation | Keep non-Git directories safe and isolate runtime state between projects | Exercise distinct temporary projects and a non-Git directory through Cortex startup and state reads | Each project sees only its own records and non-Git startup leaves unrelated state untouched | pass | Two non-Git projects stored and retrieved separate records outside their source directories, which remained empty. A symlink into another project's data was refused. | [Project isolation test](../../../../tests/unit/test_runtime_state.py)
- [required] fast-forward-and-verification | Preserve Git fast-forward behavior and commit-verification contracts | Use a local Git fixture to advance an independent copy after authorized cleanup while its local runtime state changes, and exercise exact staged-candidate checks, plan bookkeeping and repair receipts | Fast-forward succeeds and staged candidate protection, plan and roadmap bookkeeping and repair receipts still work | pass | An independent Git fixture fast-forwarded after scoped legacy cleanup while its local database changed. The staged worker committed exactly tree ade44a26f797eb99ee981f310fbe792e973b3c62 and existing recovery and bookkeeping tests passed. | [Fast-forward and resume fixture](../../../../tests/integration/test_runtime_state_protocol.py)
