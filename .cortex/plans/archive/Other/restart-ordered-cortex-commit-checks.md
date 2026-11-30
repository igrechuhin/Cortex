---
title: "Restart ordered Cortex Commit checks"
component: "Cortex Commit"
work_type: fix
status: DONE
priority: Critical
created: 2026-11-30
depends_on: []
execution: agent
---

## Goal

Make Cortex Commit create the requested commit only after a complete, current, sequential verification pass on the exact final candidate, restarting that pass from its first check after every effective repair.

## Context

Quality execution currently reaches build before formatting and strict lint, accumulates blocking errors, and still reaches the full suite. The Swift adapter can also invoke a build through its lint interface, so moving the outer check alone cannot guarantee ordering. The detached Swift path can stop tests for early Markdown findings, but this occurs after other expensive checks and is followed by a separate final Markdown check. In the reported TradeWing incident, a strict SwiftLint `large_tuple` violation defeated an approximately 70-minute pass even after tests succeeded, followed by two more full passes of approximately 69 and 67 minutes.

The requested behavior is a complete repair and restart loop. Every applicable check runs sequentially in cost and dependency order, the first blocking result ends that pass, the normal Commit agent fix workflow addresses an actionable cause, and a progressing fix triggers a fresh pass from the cheapest check. Unfixable failures and stalled or exhausted repair attempts end with diagnostics and zero commits. The final pass proves the precise commit candidate after documentation, formatting, and other mutations. A requested commit grants no push authorization.

## Scope

**in_scope**

- Standard public Cortex Commit prompt and executable workflow, the quality gate they call, and compatible ordering and repair behavior for supported languages and applicable optional modes.
- Existing strict formatting and lint, Markdown, docs, validation, Synapse parity, build, full tests, coverage and final checks, with their existing applicability and thresholds.
- Final candidate integrity, bounded whole-pass restart, public workflow regressions with deterministic command and Git substitutes, and shared server mechanics suitable for later Fix adoption. A Markdown-only scope can return its own verdict without invoking a suite, and test-bearing passes expose completed test and coverage evidence where applicable.

**out_of_scope**

- TradeWing edits or execution, changes to the public Fix orchestration, new check exemptions, threshold changes, unrelated plans, rollout, and production commits or pushes for verification.
- Creating Git worktrees or additional repository checkouts.

## Approach

Reuse the existing check processors, authenticated staged candidate and reference transaction proof where applicable, and agent fix workflows. Run independent fast guards before build and full tests. The Swift pass orders SwiftFormat, strict SwiftLint, and Markdown before remaining cheap static and structural checks. Place documentation validation, parity, type checking, and build according to their true dependencies, with the full suite last among independent checks. Preserve each existing mode's applicable checks and keep failure output available for the repair workflow.

Finish intended mutations before final verification, bind passing validation to the candidate consumed by commit creation, and invalidate it on drift or repair. Pass prior full-suite evidence only when the existing identity and input proof establishes verified current evidence and no required repair restart would be bypassed. If that proof is unavailable, run the suite. Treat the completed pass and exact candidate check as commit prerequisites.

## Implementation Steps

1. Inventory the checks and mutation points in the public Commit prompt, the zero-argument quality gate, the detached worker, the language processors, and the optional staged-final path. Preserve each check's applicability and input dependencies. Implement a shared sequential order with immediate termination and structured first-blocker diagnostics. Make fresh restart of the complete ordered gate usable by Commit and a later Fix workflow.
2. Wire both public Commit paths to the existing agent fix path for the first actionable failure, including docs, parity, build, and tests. Restart at the beginning with fresh checks after a progressing repair, and stop with the original diagnostics and a bounded outcome if repairs are unavailable, unchanged, cycling, or exhausted.
3. Finish documentation, formatting, and other candidate mutations before terminal proof. Apply all mandatory final checks and refuse commit creation for stale, deferred, filtered, incomplete, or failed evidence. Verify the exact candidate again at the commit boundary. Keep push subject to explicit separate authorization.
4. Test the public workflow with real routing and deterministic check and Git boundaries. Exercise early failures, late failures, successful restart, failure to progress, successful single commit, and candidate drift. Run the required Cortex quality and docs gates.

## Verification Checklist

- [ ] Re-read the public Commit entry, executable workflow, and phase prompts, the zero-argument quality entry point, the detached worker, the common processors, and the staged-final verifier. Check all applicable guards against recorded invocation order.
- [ ] Inspect formatting, strict lint, Markdown and static/parity failure traces. Confirm they stop before build and the full suite, and verify that no later check starts on a failed pass.
- [ ] Inspect repair and retry traces for an early failure and a late failure. Confirm the next invocation begins at the first check and invalidates prior attempt results.
- [ ] Inspect final preparation and candidate comparisons. Verify that late mutations invalidate proof, mandatory final checks remain enforced, and the commit boundary is entered once only after a green current pass.
- [ ] Confirm no production Git writes, pushes, rollout, TradeWing changes, threshold changes, new worktree, or unrelated plan execution occurred.

## Dependencies

No plan dependencies. Reuse the existing language adapters, Commit fix workflow, and project verification tools present in Cortex. The Swift-only opt-in staged-suite plan addresses a separate execution policy and is not a prerequisite.

## Success Criteria

- Each applicable check starts only after its preceding check passes. Strict SwiftFormat, SwiftLint, and Markdown failures each stop before build and the full suite.
- Both early and late fixable failures restart the complete ordered pass after a repair. Unfixable, stalled, cycling, or exhausted attempts report the blocking diagnostic and create no commit.
- A passing run proves the exact candidate after all mutations, retains mandatory final verification, calls the fake commit boundary once, and performs zero pushes. A changed candidate invalidates the right to commit.
- Project check composition, strictness, applicability and thresholds are preserved across supported paths.

## Testing Strategy

Use Arrange, Act, Assert tests for check order, short-circuiting, fresh restart, unchanged input, bounded convergence, and exact tree proof. Exercise the public Commit workflow with installed handlers and deterministic substitutes for check commands and Git writes. Cover applicable Swift, another language, docs-only, and optional or restricted modes. Retain a 95 percent target on new unit-level logic without changing repository thresholds. Verify live Cortex quality and docs gates where supported and report any environment-limited evidence.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| A previously green broad result survives a required repair | Invalidate attempt evidence and begin again at the first check using a fresh gate. |
| A late write changes the candidate after tests | Sequence mutations before final proof and compare the candidate at commit creation. |
| A cheap check is accidentally moved behind build | Assert the applicable subprocess order and early-stop behavior through the public workflow. |
| A fix workflow makes no durable progress | Stop on unchanged or repeated input and enforce a bounded retry budget. |
| A staged or filtered path omits a required guard | Require mode-appropriate complete evidence and cover drift, missing proof, and non-authorizing results. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
