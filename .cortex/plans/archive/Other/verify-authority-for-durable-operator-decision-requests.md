---
title: "Verify authority for durable operator decision requests"
component: "operator-decisions"
work_type: feature
status: DONE
priority: Critical
created: 2026-12-28
depends_on: []
execution: agent
acceptance: 1
acceptance_baseline: dbfaec72fbc35b5938f6c1092a8cdc3bab0a8aeb7515786ae941e8a36ff9aceb
---

## Goal

Persist a review request and accept one response only from an independently authorized operator or system for the exact action under review.

## Context

The user selected external decisions inspired by DFL 0.10.0 at `cb24ab6`. Cortex already protects plan holds, archive approvals and reruns. This plan supplies the shared evidence and authority contract. The following plans own workflow transitions, the queue and update reviews.

## Scope

**in_scope**

- Durable typed requests, immutable review history, scoped authority verification, expiry, invalidation, refresh, revision and atomic consumption.
- Private feedback with restricted access and redacted evidence references.

**out_of_scope**

- No workflow execution, queue interface, update activation or changes to protected policies. A decision cannot grant commit, push, deployment or host trust.
- No new MCP tools. Extend existing operations only.
- No Git worktrees, clones or additional repository checkouts for coding, tests or experiments. Work sequentially in the existing checkout.

## Approach

Give the existing MCP surface a typed request and response contract. Separate request data from authority under operator control. Verify an independent identity, authorization and scope at submission and again before consumption. An agent can propose work and read permitted status. Agent-provided identities, flags, hashes and editable files cannot establish authority.

## Implementation Steps

1. Trace `src/cortex/core/operator_plan_holds.py`, `reversible_archive_policy.py` and `workflow_rerun.py`. Specify protected operator and authorized-system evidence, project binding and permitted response types.
2. Persist request ID, project, run, step, attempt, action, scope, review round, expiry and a versioned evidence manifest. Bind the plan and each reviewed material by canonical path, existence and digest. Include the exact candidate commit or staged tree when applicable.
3. Verify current evidence, authority and request generation under serialized state transitions. Record response identity and history durably before issuing a single-use consumption receipt. Refuse expired, revoked, superseded and cross-scope answers.
4. Define refresh with a new ID in the same round and revision with a new ID in the next round. Retain invalidation history and protect comments outside public logs. Document the existing MCP operations in `docs/api/tools.md`.

## Verification Checklist

- [ ] Step 1. Compare trust sources with the existing policy readers. Confirm the caller cannot select a weaker verifier or mint approval.
- [ ] Step 2. Re-read storage and replay paths. Check missing versus empty files, links, changed plans, candidate identity and privacy across restart.
- [ ] Step 3. Inject competing answers, revocation between submission and consumption and interruption at each persistence boundary. Check receipt uniqueness.
- [ ] Step 4. Inspect old and new requests after restart. Search diagnostics, timeline and public output for private sentinels.

## Dependencies

First task in the agreed implementation sequence. No prerequisite plan. Reuse protected policy readers and existing project identity and persistence primitives.

## Success Criteria

- [required] binding | Recover the complete review subject | Restart after recording plan, file, absent target, step, attempt, action, scope and Git candidate fixtures | The request retains its ID, project, run, round, expiry and every exact evidence field | pass | Reopening the store preserved the subject, project, round, deadline, empty and absent file identities and both Git candidates. | [binding tests (Cortex 494eb103a94a)](../../../../tests/experience/test_decision_evidence.py)
- [required] authority | Admit only independently trusted responses | Submit authorized human and system answers alongside agent flags, copied digests, invented IDs and editable policy fixtures | Only independently authenticated and authorized responders can submit a matching answer | pass | Operator and system attestations succeeded. Mismatched fields, duplicate rows and agent claims failed. | [authority tests (Cortex 494eb103a94a)](../../../../tests/experience/test_decision_authority.py)
- [required] consume | Revalidate at the moment of use | Revoke the responder or expire the request after submission and try a different project, run, step, attempt or action | Every invalid case prevents consumption and records a bounded reason | pass | Every subject field, project and pipeline mismatch refused use. Revocation, substitution and expiry invalidated the answer. | [consume tests (Cortex 494eb103a94a)](../../../../tests/experience/test_decision_transitions.py)
- [required] drift | Invalidate stale evidence | Change plan bytes, path target, existence, file digest, candidate commit or staged tree separately | The old answer cannot authorize any changed subject | pass | Changes to plan, file contents, presence, symlink, HEAD or staged tree invalidated the decision. | [drift tests (Cortex 494eb103a94a)](../../../../tests/experience/test_decision_transitions.py)
- [required] race | Consume at most one valid decision | Race conflicting responses and repeated consumers, then interrupt persistence and retry | One durable answer wins and at most one consumption receipt is effective across restart | pass | Competing clients received one accepted response and one receipt. Interruptions before commit rolled back and lost replies could not replay. | [race tests (Cortex 494eb103a94a)](../../../../tests/experience/test_decision_transitions.py)
- [required] rounds | Keep refresh and revision distinct | Refresh once, revise once and replay each earlier response | Refresh has a new ID in the same round, revision advances one round and all earlier IDs are unusable | pass | Refresh preserved round 1 and revision advanced to round 2 with a third ID. Earlier IDs refused consumption. | [rounds tests (Cortex 494eb103a94a)](../../../../tests/experience/test_decision_transitions.py)
- [required] privacy | Restrict review material and permissions | Read private feedback with and without access and probe existing hold, archive, rerun, commit, push, deployment and host checks | Private text stays restricted and no existing authority can be bypassed | pass | Only the scoped authenticated reader received feedback. Logs, serialized storage and public status excluded it. Existing permissions rejected decision receipts. | [privacy tests (Cortex 494eb103a94a)](../../../../tests/experience/test_decision_transitions.py)

## Testing Strategy

Use fake trusted authorities, independent untrusted callers, a controlled clock and concurrent clients against disposable state. Exercise restart and refusal through existing MCP entry points without real grants. Use Arrange, Act, Assert for unit, integration and negative cases. Require at least 95% coverage of changed code through the Cortex quality gate. Record observed results against each criterion. Keep existing project checks and avoid blanket skips. Use standalone `# AI:` comments above non-obvious implementation decisions.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| The caller may impersonate the operator | Obtain authority from separately controlled evidence and reject unknown provenance. |
| A crash may replay a response | Commit transitions atomically with a unique receipt and explicit invalidation history. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
