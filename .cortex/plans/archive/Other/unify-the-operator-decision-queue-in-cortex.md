---
title: "Unify the operator decision queue in Cortex"
component: "operator-queue"
work_type: feature
status: DONE
priority: Critical
created: 2026-12-28
depends_on: ["suspend-and-resume-workflows-at-operator-decisions"]
execution: agent
acceptance: 1
acceptance_baseline: 8f3059e8990acd900b0a8b17be1a2db7730ace9adfbc739516ad76949d30a5f9
---

## Goal

Give operators one bounded decision queue with accurate next actions and let `/cortex:do` continue independent eligible work.

## Context

The user requested a shared operator view of workflow decisions, plan holds, archive approvals, refactoring requests and reruns. Their authorization rules differ. The previous plans own evidence, responses and workflow transitions. This plan owns discovery, safe routing and selection. The update review adapter follows separately.

## Scope

**in_scope**

- Read-only list, search and inspection through existing MCP operations for explicitly authorized projects.
- Source-specific next actions, verified response routing where supported and waiting-aware plan selection.

**out_of_scope**

- No filesystem discovery of arbitrary projects, unrestricted cross-project aggregation, universal approval switch, new persistent agent blocks or changes to dependency semantics.
- No new MCP tools. Extend existing operations only.
- No Git worktrees, clones or additional repository checkouts for coding, tests or experiments. Work sequentially in the existing checkout.

## Approach

Project each supported source into a typed summary with stable identity, project, action, scope, state, revision, expiry, review round, evidence reference and permitted next actions. Filter by independent access policy before search, counts or pagination. Recheck access at inspection and response time. Keep source policies authoritative and expose unsupported changes as instructions for the operator.

## Implementation Steps

1. Map `operator_plan_holds.py`, `reversible_archive_policy.py`, `refactoring/approval_manager.py`, `workflow_rerun.py` and workflow requests to bounded read-only source adapters.
2. Expose paginated search and detail on the existing MCP surface. Bind cursors to authorized scope and revision, cap page and detail sizes, and report stale or unavailable evidence.
3. Route supported responses through the verified authority contract. Require the exact request revision and recheck source-specific permission. Retain protected policy actions at their original authority.
4. Integrate waiting state with `ordered_do_candidates` in `src/cortex/tools/plans/plan_graph.py` and session selection. Keep dependencies and holds intact. Preserve explicit plan scope and sticky partial selection rules.
5. Document operator use in `docs/api/tools.md` and run real MCP client and restart scenarios.

## Verification Checklist

- [ ] Step 1. Review each adapter for project binding, read permissions, private fields and unintended state writes. Check which sources require independent host action.
- [ ] Step 2. Trace list, count, search, cursor and inspection responses with two authorized projects and an excluded sentinel project.
- [ ] Step 3. Inspect all mutation paths for privilege transfer, direct policy writes and side effects from ordinary reads.
- [ ] Step 4. Compare ordinary, explicit and sticky selection before, during and after a wait and verify no manual block was persisted.
- [ ] Step 5. Compare queue results with the source records and actual `/cortex:do` selection after reconnect.

## Dependencies

Follows `suspend-and-resume-workflows-at-operator-decisions` in the agreed implementation sequence. Use the durable decision and workflow state contracts through the preceding plan.

## Success Criteria

- [required] inventory | Present all five sources without changing their policies | Load one hold, archive approval, refactoring request, rerun and workflow decision | Each item exposes its source, revision, evidence and valid next actions exactly once | pass | All five sources appeared once with distinct IDs, revisions and source-specific actions. Policy and refactoring store contents were unchanged. | [inventory tests (Cortex 494eb103a94a)](../../../../tests/tools/test_queue_sources.py)
- [required] bounded | Keep search and inspection passive and bounded | Exercise multiple pages, repeated searches, overlarge inputs and expired cursors through MCP | Results obey limits and deterministic ordering, stale cursors are reported and no decision, lease or policy is changed | pass | Repeated search and pagination were stable. Oversized inputs were refused and changed queries, access or deadlines invalidated cursors. The filesystem snapshot matched. | [bounded tests (Cortex 494eb103a94a)](../../../../tests/tools/test_decision_queue.py)
- [required] access | Isolate projects before every read | Query unauthorized IDs, search for private sentinels, reuse a foreign cursor and revoke access between list and detail | No hidden item, count, comment or evidence leaks and no arbitrary path is scanned | pass | Two authorized projects kept identical native IDs separate. An excluded project had no reads or count and revoked access prevented inspection. | [access tests (Cortex 494eb103a94a)](../../../../tests/tools/test_decision_queue.py)
- [required] routing | Preserve verified response authority | Submit trusted and untrusted responses, stale revisions and requests requiring host policy | Only supported verified actions reach their owner and protected policies remain independently enforced | pass | Forged verdicts and stale requests failed. One verified import succeeded and access revocation during verification rolled it back. | [routing tests (Cortex 494eb103a94a)](../../../../tests/tools/test_decision_queue.py)
- [required] selection | Keep independent work selectable | Put one task into a wait alongside its dependent, an unrelated ready task and a held task | Ordinary selection chooses the independent task only, preserves true blockers and creates no persistent agent hold | pass | A waiting review left unrelated work selectable while dependency blockers, operator holds, READY statuses and plan bytes stayed intact. | [selection tests (Cortex 494eb103a94a)](../../../../tests/tools/test_queue_selection.py)
- [required] scope | Preserve explicit and sticky behavior | Select a named waiting plan, repeat with an eligible partial task and then resolve the wait | Explicit scope never substitutes another task, eligible partial work keeps precedence and resolved work becomes selectable normally | pass | Named waiting work returned no substitute. Eligible partial work kept priority and verified dispatch restored ordinary selection. | [scope tests (Cortex 494eb103a94a)](../../../../tests/tools/test_queue_selection.py)
- [required] reconnect | Keep queue and selection consistent across clients | Restart a real stdio server between list, inspect and authorized response and compare session selection with the graph | Identity persists, response appears once and the two selectors agree after recovery | pass | Three stdio processes agreed on queue identity and session, preview and graph selection across import and continuation. Replay returned stale. | [reconnect tests (Cortex 494eb103a94a)](../../../../tests/workflows/test_queue_restart.py)

## Testing Strategy

Exercise real MCP client calls using disposable project registries, isolated source fixtures and denial controls. Compare state before and after reads. Include duplicate IDs across projects and partial or unavailable source data. Use Arrange, Act, Assert for unit, integration and negative cases. Require at least 95% coverage of changed code through the Cortex quality gate. Record observed results against each criterion. Keep existing project checks and avoid blanket skips. Use standalone `# AI:` comments above non-obvious implementation decisions.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Queue aggregation can expose unrelated records | Authorize projects before filtering and withhold private fields by default. |
| Waiting can starve eligible work | Derive temporary eligibility from current decisions and preserve original dependencies. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
