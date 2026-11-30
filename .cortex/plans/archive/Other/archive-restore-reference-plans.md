---
title: "Archive and restore Reference plans"
component: "Plan lifecycle"
work_type: feature
status: DONE
priority: High
created: 2026-11-30
depends_on: ["archive-restore-deferred-plans"]
execution: agent
---

## Goal

Enable verified operators to archive an eligible plan into `archive/Reference` and restore that same plan through the shared reversible lifecycle.

## Context

Operators need a distinct archive category for plans kept as reference. An archived Reference plan is excluded from the active queue and remains readable by its original identity. Reference designation records the operator's decision and leaves an outstanding dependency unsatisfied. The Deferred prerequisite implements the secure transaction, identity, graph and restore mechanics this plan reuses.

## Scope

**in_scope**

- Add Reference to the completed category-aware Plan archive and restore operations. Use the same authority and transaction with the selected Reference category.
- Verify public archive searching, active list and Do exclusion, outstanding dependencies, reference preservation, and current status on restoration for the Reference category.

**out_of_scope**

- A second transaction or restore implementation, migration of current plans, autonomous archive decisions, changes to DONE or CANCELLED behavior, and real TradeWing plan operations.
- Production Git writes, commits, pushes, rollout, worktrees, and additional checkouts.

## Approach

Extend the existing category mapping and public operation routing with a fixed Reference destination. Reuse the common operator authorization, exact plan identity, guarded preview and apply, reason and snapshot preservation, conflict handling, and restoration. Keep Reference and Deferred discoverable distinctly through archive-aware reads. Preserve the original plan, owner, status metadata, dependency edges, linked documents, and roadmap history during the round trip.

Keep Reference outside active queues and Do candidates, with its dependency edges still outstanding. Reject conflicting same-slug active or archived artifacts and mismatched authority without partial edits. Reconcile the restored plan against the current graph, verified holds, and its execution owner.

## Implementation Steps

1. Read the shared lifecycle delivered by the Deferred plan. Register Reference through the common category mechanism and use the common protection, transaction, graph and restoration paths.
2. Exercise Reference archive and restore through public Plan tooling. Verify archived search and exact lookup, active and Do exclusion, correct category and reason, references, distinct categories, and current restore status.
3. Add focused compatibility coverage for conflicts across active and archive categories, unsatisfied Reference prerequisites, normal completed and cancelled prerequisites, and recovery using fixtures only. Run the Cortex quality and docs gates.

## Verification Checklist

- [ ] Re-read the shared archive and restore implementation and Reference entry path. Confirm the same authorization and transaction code runs for both categories.
- [ ] Verify `archive/Reference` in public get and archive-aware list. Compare the original plan identity, owner, status history, links, and dependencies before archive and after restore.
- [ ] Verify public graph and exact-plan Do behavior while the Reference plan is archived. Confirm that declared dependents stay blocked and that tests cover same-slug conflicts across categories.
- [ ] Verify after restore that one active identity and its roadmap registration are consistent with current dependencies and verified holds. Run Cortex quality and docs gates.

## Dependencies

`archive-restore-deferred-plans` must finish and supply the shared operator-authorized archive and restore lifecycle.

## Success Criteria

- A verified operator can use the shared public lifecycle to archive a plan as Reference and restore it with the same identity, history, owner, links and dependency declarations.
- Archive-aware reads distinguish Reference from Deferred. Active listings, counts and Do exclude Reference, and Reference does not satisfy an outstanding dependency.
- Restore reconciles current state and roadmap registration, and collisions or inconsistent authority cause no partial writes. Existing DONE and CANCELLED behavior is preserved.

## Testing Strategy

Use Arrange, Act, Assert focused integration cases through public Plan, list, get, graph and exact-plan Do selection. Test successful Reference round trips, category mismatches and duplicate identities, dependency blocking, restoration after prerequisite changes, and ordinary archival compatibility. Target 95 percent coverage of added unit-level logic without changing repository thresholds. Use scoped fixtures and avoid real plan moves.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Reference and Deferred disagree on lifecycle behavior | Use one category-aware transaction and verify common behavior in fixtures. |
| A Reference item is mistaken for completed work | Verify graph dependencies stay outstanding and active selection excludes it. |
| A plan exists in two locations after restore | Share exact identity and collision validation and test all category boundaries. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._

## Partial Progress Log

- 2026-11-30 — Enabled Reference through the shared reversible lifecycle. All nine Reference regressions, native stdio round-trip and docs passed. Guarded broad job `efec7b198666` passed 9,059 tests, skipped four, and timed out on 12 existing tests. The 12 passed in isolated job `ecaf011fa88a`. The final broad gate remains open. Files include `plan_archive_category.py`, `plan_identity.py`, `canonical_reads.py`, `tools.md`, `plan_reversible_archive_support.py`, and `test_plan_reference_archive.py`.
