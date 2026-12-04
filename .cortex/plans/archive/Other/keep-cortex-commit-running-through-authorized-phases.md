---
status: DONE
acceptance: 1
acceptance_baseline: a5941616f5176f061d5fd89071b1698baa61b21d841e00f0685b42e71ccebf26
---

## Goal

Complete an authorized ordered commit in one invocation when verification and bounded repairs allow it.

## Context

TradeWing stopped once for redundant Git authorization and later reported terminal three-attempt limits. The ordered worker already persists active checks and exact-tree receipts.

## Scope

in_scope: shared commit instructions and workflow regression coverage.
out_of_scope: new staging authority, publishing, attempt budget increases, or staged-tree guard changes.

## Approach

Clarify scope, explicit local Git authority, unchanged-task polling, and targeted repair routing in the public workflow.

## Implementation Steps

1. Align the public entry points and continuation contract.
2. Exercise success, pending verification, effective repair, and terminal blockers.

## Verification Checklist

- Exercise the ordered worker and public workflow tests.

## Dependencies

Existing ordered commit worker and Cortex MCP.

## Success Criteria

- [required] continuation | Preserve same-run continuation and stop conditions | Run public workflow and ordered worker regressions | Success, retry and terminal blocker verified | pass | Focused Cortex gate passed for the packaged Codex skill, public Workflow, and native gate on disposable repositories. The fixtures cover normal commit, reattachment, repaired-candidate retry, and refusal after staged drift. Live Desktop slash invocation was outside this verification. | [Ordered gate regressions](../../tests/unit/test_pre_commit_final_tree.py)

## Testing Strategy

Use disposable repositories and fixture agents.

## Risks and Mitigation

Keep full proof, the attempt limit and existing Git authorization boundaries.

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
