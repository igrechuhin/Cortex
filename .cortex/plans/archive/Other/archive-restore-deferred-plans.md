---
title: "Archive and restore Deferred plans"
component: "Plan lifecycle"
work_type: feature
status: DONE
priority: High
created: 2026-11-30
depends_on: []
execution: agent
---

## Goal

Let a verified operator reversibly remove an eligible plan from active work into `archive/Deferred`, with its identity and history intact and its outstanding dependencies represented accurately.

## Context

Dependency blockers and administrator-approved holds are independent of a decision to defer work. A blocked plan remains active until an operator separately approves archival. Current completion and cancellation operations provide guarded moves and roadmap updates, but neither represents an outstanding plan that can later be restored under its original identity. The Deferred and Reference categories must remain distinct. This plan owns the common reversible transaction and Deferred behavior. The dependent Reference plan adds that category through the common implementation.

## Scope

**in_scope**

- Public Plan operations for previewing, authorizing, applying, and safely retrying Deferred archive and restore.
- Shared transaction, category boundaries, preserved source and durable lifecycle metadata, graph and roadmap behavior, archive lookup, and regression coverage through Plan and Do.

**out_of_scope**

- Enabling Reference archival, bulk migration, autonomous deferral, changes to the existing hold policy or completion semantics, and real TradeWing plan operations.
- Production Git writes, commit, push, rollout, worktrees, and additional checkouts.

## Approach

Reuse established plan identity and path resolution, the digest and preview pattern from cancellation, the locked and recoverable completion transaction, and existing graph reconciliation. Require verified operator authority for the exact project, plan, category, action, and reason. An agent-authored reason, a plan's current status, and an ordinary preview are insufficient authority. Bind apply to the observed inputs and reject stale, ambiguous, conflicting, or unsafe paths without partial writes.

Store the archived plan and its archival record so the original slug, status and owner metadata, reason, history, dependencies, roadmap context, and linked documents survive relocation and restore. Keep Deferred entries out of active work and Do selection while keeping archive reads discoverable. Resolve historic references to the stable identity or update required path references transactionally. A Deferred entry is an outstanding dependency. On restore, reactivate the same identity, restore the roadmap registration, and compute the current effective status from current dependencies, known execution owner, verified holds, and recognized history. Keep ordinary completion and cancellation semantics.

## Implementation Steps

1. Trace public Plan dispatch, existing cancellation approval and raw digest handling, completion transaction recovery, protected operator holds, plan identity, roadmap references, and Do enumeration. Define one common category-aware archive and restore contract with validated authorization and typed diagnostics.
2. Implement guarded preview and apply for Deferred, using one transaction to protect active and archived plan paths, archival reasons and metadata, and the live roadmap entry and linked references. Verify exact input and safe paths, handle retries idempotently, and detect duplicates or destination conflicts before mutation.
3. Integrate category-aware archive discovery and dependency resolution. Keep Deferred plans out of default active lists, counts, and Do candidates. Keep required dependency edges outstanding. Restore through the public operation and reconcile current graph status, verified holds, and roadmap registration.
4. Test the public Plan, list, get, graph, validation, and exact-plan Do selection paths on local fixtures. Cover successful round trips, stale digest and permission errors, duplicate identities, rollback or interruption, changed dependencies at restore, and completion and cancellation compatibility.

## Verification Checklist

- [ ] Re-read Plan dispatch, cancellation and completion safeguards, administrator hold verification, and path resolution. Confirm exact operator authorization and tested limits.
- [ ] Inspect Deferred archive contents and restore receipts. Verify original identity, metadata, linked documents, history, dependency edges, and roadmap consistency across successful and rejected moves.
- [ ] Read active and archive Plan listings and graph output, and exercise exact-plan Do selection with a fixture. Confirm archived Deferred entries are excluded from active counts and cannot satisfy outstanding dependencies.
- [ ] Test previously blocked, agent-owned, and operator-owned fixture plans, changed prerequisites at restore, idempotent retries, and no partial mutation after faults. Run Cortex quality and docs gates.

## Dependencies

No plan dependencies. Existing Plan cancellation, completion transaction, and verified operator hold code provide implementation patterns. The separate Reference plan depends on this shared implementation.

## Success Criteria

- A verified operator can preview, archive, and restore the same eligible Deferred plan. The archive explains the decision, retains its history and references, and can be found with archive-aware read operations.
- Active listings, counts, and Do omit Deferred plans, while dependents still report Deferred prerequisites as outstanding. DONE and CANCELLED behavior is preserved.
- Restore produces exactly one active identity and a consistent roadmap entry with current verified status and original execution owner. Conflicting, stale, unverified, and interrupted actions leave a diagnosable, recoverable state.
- Public-workflow regressions pass without operating on a real project plan.

## Testing Strategy

Use Arrange, Act, Assert unit and integration tests for authorization, path and identity checks, archival and restoration lifecycle, dependency semantics, and interrupted recovery. Exercise real public Plan tool routing and Do eligibility against scoped fixtures. Target 95 percent coverage for changed unit-level logic while preserving project thresholds. Prove legacy completion, cancellation, and administrator hold workflows still pass.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| An agent archives work using a fabricated reason | Require verified operator authority tied to the exact requested action and candidate. |
| Archival accidentally satisfies a required dependency | Preserve outstanding graph semantics and test existing DONE and CANCELLED results. |
| A move separates the roadmap entry from the plan | Reuse guarded, locked, recoverable transaction behavior and verify both sides of the move. |
| Restore applies an obsolete status | Reconcile current graph dependencies and trusted holds, preserving original owner and historical status. |
| Linked history breaks after relocation | Preserve stable identity and verify archive-aware lookup and any necessary path updates. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
