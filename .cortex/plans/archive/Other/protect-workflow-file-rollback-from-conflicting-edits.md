---
title: "Protect workflow file rollback from conflicting edits"
component: "session-file-snapshots"
work_type: fix
status: DONE
priority: Critical
created: 2026-12-28
depends_on: []
execution: agent
acceptance: 1
acceptance_baseline: 90ac0ba6f41c5c9f4afc7f348593eddb999cf56186994858af9e50a97ebf1854
---

## Goal

Make file rollback through `pipeline_handoff` reversible and safe when a user edits the same paths or a restore stops midway.

## Context

The user selected the rollback safeguards from DFL 0.7.0. In `src/cortex/core/file_snapshot.py`, `FileSnapshot.restore` overwrites text or deletes a later file. `FileStateCache.restore` restores one entry at a time. A prior snapshot alone cannot establish which changes belong to the workflow.

## Scope

**in_scope**

- Session file snapshots, read-only change previews, conflict checks, recovery and existing MCP operations.
- File creation, removal, exact bytes, permissions, Git path history and index evidence.

**out_of_scope**

- No automatic reset, checkout, staging or restoration of unrelated files. Leave commit checkpoints and plan archival transactions separate.
- No Git worktrees, clones or additional repository checkouts for implementation, tests or experiments. Work sequentially in the existing checkout.

## Approach

Persist a versioned manifest of the paths the operation actually changed. Bind preimages and verified postimages to the owning session and operation at the write boundary. Unknown ownership or incomplete evidence must prevent automatic restore. Reuse the conflict checks in `completion_transaction_recovery.py` where appropriate.

## Implementation Steps

1. Trace `op_snapshot` and `op_rollback` in `pipeline_handoff_io.py`. Capture exact bytes, file type, mode and existence with distinct path identities. Seal only changes observed at an owned write.
2. Expose a bounded read-only preview on the existing handoff surface. Validate every target against its recorded postimage, project root, branch, affected index entries and intervening history before mutation.
3. Journal the restore. Recheck ownership at each replacement, recover interrupted work without overwriting concurrent edits and make retries idempotent.
4. Document refusal and recovery in `docs/api/tools.md`. Extend `tests/unit/core/test_file_snapshot.py` and public handoff scenarios.

## Verification Checklist

- [ ] Step 1. Re-read capture and finalization paths. Check path collisions, absent files, links and unsupported legacy snapshots.
- [ ] Step 2. Inspect preview and restore together. Confirm unrelated edits remain eligible and reverted commits on affected paths still cause conflicts.
- [ ] Step 3. Inspect recovery at each write boundary and compare the complete index and unaffected files before and after.
- [ ] Step 4. Match the documented decisions to observed preview, conflict, successful restore and interrupted restore responses.

## Dependencies

First task in the agreed implementation sequence. No prerequisite plan. Reuse the existing session and Git access helpers.

## Success Criteria

- [required] owned-changes | Restore only verified workflow edits | Exercise modified, created, removed and skipped files including binary bytes, CRLF and executable mode | Exact original bytes, permissions and existence return only for owned changes | pass | Exact binary and CRLF bytes, mode 0751 and presence restored for owned modifications, removals and creations. Skipped files stayed intact. | [owned-changes tests (Cortex 494eb103a94a)](../../../../tests/tools/test_snapshot_recovery.py)
- [required] preview | Show proposed changes before restoration | Inspect a mixed snapshot twice and compare files, index and snapshot state | Both previews identify the same actions and conflicts with zero mutations | pass | Identical previews listed replace, remove, skip and create with conflicts. The complete file map and index stayed unchanged. | [preview tests (Cortex 494eb103a94a)](../../../../tests/tools/test_snapshot_recovery.py)
- [required] all-paths | Reject a conflict anywhere before writing | Introduce a late edit or staged change on the last path and repeat with a different branch, rewritten history and a commit followed by a revert | Every case reports a conflict and leaves every target and the index unchanged | pass | Last-path edits, changed staging, branch switch, rewritten history and a reverted commit each prevented all writes under scripted Git observations. | [all-paths tests (Cortex 494eb103a94a)](../../../../tests/tools/test_snapshot_recovery.py)
- [required] evidence | Reject unproven ownership | Exercise missing, truncated, legacy and foreign records plus a replaced link or ambiguous target | Each request refuses restoration and preserves all files | pass | Missing, truncated, legacy, foreign, unbound, linked and ambiguous inputs were refused with targets preserved. | [evidence tests (Cortex 494eb103a94a)](../../../../tests/tools/test_snapshot_recovery.py)
- [required] recovery | Recover interrupted rollback safely | Stop after each write, retry and inject a competing edit during recovery | Retries converge exactly once or report the conflicting path without overwriting the competing edit | pass | Retries after three replacements, six journal writes and interrupted link installation converged. Competing edits survived. | [recovery tests (Cortex 494eb103a94a)](../../../../tests/tools/test_snapshot_recovery.py)
- [required] unrelated | Preserve unrelated Git changes | Simulate changes and commits on other paths during a successful restore | Unrelated data and staged entries remain byte-identical | pass | An unrelated simulated commit allowed restoration while the complete scripted index and unrelated edits stayed byte-identical. | [unrelated tests (Cortex 494eb103a94a)](../../../../tests/tools/test_snapshot_recovery.py)

## Testing Strategy

Use synthetic files and scripted Git observations through the public MCP entry point. Inject failures at journal and replacement boundaries. Use Arrange, Act, Assert for unit, integration and negative cases. Require at least 95% coverage of changed code through the Cortex quality gate. Record observed results against each criterion. Keep existing project checks and avoid blanket skips. Use standalone `# AI:` comments above non-obvious implementation decisions.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| A matching file may belong to another writer | Require independent operation evidence and recheck before replacement. |
| A crash can leave mixed states | Persist recovery evidence before each destructive action. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
