---
title: "Suspend and resume workflows at operator decisions"
component: "workflow-decision-states"
work_type: feature
status: DONE
priority: Critical
created: 2026-12-28
depends_on: ["verify-authority-for-durable-operator-decision-requests"]
execution: agent
acceptance: 1
acceptance_baseline: 7bf1f0984f0eb33773036626a12f8c48616f5084a6f7c96da5a3eeabd185999c
---

## Goal

Suspend a workflow at an external decision and continue the correct branch after a verified answer without repeating work.

## Context

The user selected restart-safe decision gates after reviewing DFL `cb24ab6`. A waiting workflow must release idle resources while retaining its execution identity and review evidence. The preceding plan verifies responses. This plan owns transitions, timing and effect recovery. The next plan supplies operator discovery and task selection.

## Scope

**in_scope**

- Explicit `waiting_for_decision`, `revision_requested` and `rejected` states, plus approval, revision with feedback, rejection, refresh and leaving a request pending.
- Existing handoff, timeline, attempt history, recovery, nested workflow and preview paths.

**out_of_scope**

- No new queue, automatic publication, automatic undo, independent approval creation or transfer of permissions to reruns.
- No new MCP tools. Extend existing operations only.
- No Git worktrees, clones or additional repository checkouts for coding, tests or experiments. Work sequentially in the existing checkout.

## Approach

Persist a suspension checkpoint and request reference before releasing ownership of idle work. Distinguish active execution time from wall-clock authorization deadlines. On continuation, reacquire ownership and check the original run, dependencies, current evidence and verified response. Write the decision and handler progress durably before any effect. Reconcile uncertain results before retry.

## Implementation Steps

1. Extend `phase_outcomes.py`, phase contracts and `pipeline_handoff.py` with explicit transitions. Preserve the parent step and child gate identity. Keep preview and inspection passive.
2. Update `workflow_history.py`, `workflow_attempt.py` and `workflow_recovery.py` to preserve request and attempt identity across restart. Release idle locks only after actual workers stop. Exclude waiting intervals from `remaining_seconds` and retries while preserving absolute expiries.
3. Map approved decisions to the authorized continuation. Revision delivers protected feedback once and returns to the defined revision step for a new review round. Rejection runs only its permitted handler and ends the branch. Refresh replaces stale review evidence in the same round.
4. Exercise parent and child recovery through real MCP restarts. Document decision outcomes, waiting budgets and recovery in `docs/guides/workflows.md`.

## Verification Checklist

- [ ] Step 1. Inspect all status mappings and timeline projections. Confirm waiting, revision and rejection cannot appear as successful completion.
- [ ] Step 2. Trace disconnection and reattachment with a controlled clock. Check live worker, lease and expiry behavior separately.
- [ ] Step 3. Compare each transition with its recorded decision, handler receipt and downstream calls. Check stale evidence and unresolved effects.
- [ ] Step 4. Inspect `tests/workflows/test_mcp_restart.py`, timeline output and rerun permissions for duplicate actions or leaked feedback.

## Dependencies

Follows `verify-authority-for-durable-operator-decision-requests` in the agreed implementation sequence. Consume only verified request records and receipts from the preceding plan.

## Success Criteria

- [required] wait | Suspend without idle workers or budget drain | Leave a decision pending across disconnect and restart, advance a controlled clock and inspect twice | The same run and request remain waiting without live agent, held idle work lock, retry charge or active time loss | pass | After 60 idle days the original run, request, remaining time and retry count were unchanged. Live workers prevented suspension. | [wait tests (Cortex 494eb103a94a)](../../../../tests/experience/test_workflow_wait.py)
- [required] expiry | Keep protective deadlines and input checks live | Expire a grant or change scope, plan, dependency or staged candidate during a wait | Continuation is refused before effects and stale evidence cannot acquire new authority | pass | Expiry, revoked authority and changed plan, dependency, scope or staged evidence prevented continuation before dispatch. | [expiry tests (Cortex 494eb103a94a)](../../../../tests/experience/test_workflow_wait.py)
- [required] approve | Resume approved work once | Disconnect after durable approval and retry continuation twice | The recorded decision precedes one authorized continuation and completed upstream work never repeats | pass | Only the authorized next phase published once. Repeated continuation reconciled the receipt and refused to repeat earlier work. | [approve tests (Cortex 494eb103a94a)](../../../../tests/experience/test_workflow_wait.py)
- [required] revise | Resume an interrupted revision handler | Request changes with feedback and interrupt before and after its recorded effect | The same handler reconciles once, feedback reaches the intended revision and the next review advances a round without a second answer to the old request | pass | Private feedback reached the authorized handler once. Interrupted dispatch reconciled and resubmission required a published revision before round 2. | [revise tests (Cortex 494eb103a94a)](../../../../tests/experience/test_workflow_wait.py)
- [required] reject | End the rejected branch safely | Restart during rejection handling and retry the old request | The handler completes once or reports unresolved evidence, rejection stays visible and no downstream publication or rollback occurs | pass | Before and after commit interruptions reconciled to a terminal rejection with no next phase, replay or downstream writes. | [reject tests (Cortex 494eb103a94a)](../../../../tests/experience/test_workflow_wait.py)
- [required] refresh | Replace only the requested review | Refresh a stale request and leave its replacement pending | A new ID keeps the same round and the previous response cannot be reused | pass | Replacement retained round 1 with a fresh ID. The old decision failed and its successor stayed pending. | [refresh tests (Cortex 494eb103a94a)](../../../../tests/experience/test_workflow_wait.py)
- [required] nested | Propagate a child wait to its parent | Suspend a child, restart both and resolve the gate | The parent waits without advancing and follows the child outcome exactly once | pass | Parent and child remained waiting through restart. Three MCP processes observed one publication for each run after the verified answer. | [nested tests (Cortex 494eb103a94a)](../../../../tests/workflows/test_workflow_wait_restart.py)
- [required] isolation | Preserve preview, history and rerun boundaries | Preview a decision, inspect a completed wait and start an independently authorized rerun | Preview creates no request, history redacts private text and the fresh run inherits no decision or grant | pass | Preview stored no request and timeline excluded private feedback. A separately authorized rerun started without its previous gate. | [isolation tests (Cortex 494eb103a94a)](../../../../tests/experience/test_workflow_recovery.py)

## Testing Strategy

Combine deterministic transition fixtures in `tests/experience/test_workflow_recovery.py` with real stdio restart traces and exact handler invocation counts. Inject failures around decision and effect writes. Use Arrange, Act, Assert for unit, integration and negative cases. Require at least 95% coverage of changed code through the Cortex quality gate. Record observed results against each criterion. Keep existing project checks and avoid blanket skips. Use standalone `# AI:` comments above non-obvious implementation decisions.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Suspension could silently extend approvals | Track absolute expiry independently of active execution time. |
| A crash can obscure an external effect | Require durable receipts or explicit reconciliation before further work. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
