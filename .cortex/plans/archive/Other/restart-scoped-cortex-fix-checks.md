---
title: "Restart scoped Cortex Fix checks"
component: "Cortex Fix"
work_type: fix
status: DONE
priority: High
created: 2026-11-30
depends_on: ["restart-ordered-cortex-commit-checks"]
execution: agent
---

## Goal

Make both public Cortex Fix paths own one ordered verification and repair loop per requested scope, with a fresh pass after each effective repair and a bounded diagnostic stop.

## Context

The native all-target path runs a coverage check before other repairs, and the quality and test repair handlers can each run another full gate. The native Markdown-only path reaches a full gate to obtain a rumdl verdict. The executable Fix path can also repeat checks across repair phases. The requested workflow should stop on the first blocking result, repair it using the appropriate agent, and restart the requested scope from its cheapest applicable check.

## Scope

**in_scope**

- Native Fix prompt, executable Fix workflow and their repair-agent contracts as needed for the all, quality, tests, docs and coverage targets.
- Reuse of the shared ordered pass, diagnostics, and fresh restart from the prerequisite. The Markdown-only scope runs Cortex rumdl and applicable docs checks. Source scopes retain required tests and measured coverage where applicable.

**out_of_scope**

- Cortex Commit workflow changes, changes to project strictness or thresholds, Git worktrees or additional checkouts, and any commit, submodule commit, push, deployment, or rollout.

## Approach

Let the public Fix coordinator run each pass in cost and dependency order and stop on the first blocker. Give the selected repair agent the failing check and its diagnostics. Ask the repair agent to correct the cause without starting an independent full gate. Start a fresh pass from the first check after a verified change. Stop with diagnostics when the cause cannot be repaired, the candidate does not progress, a prior candidate reappears, or the retry budget is exhausted.

Retain the requested scope's existing applicability and coverage threshold. Observe a genuine completed test and coverage result before accepting a test-bearing scope. A Markdown-only scope obtains its verdict from the real Cortex Markdown checker and applicable docs validation.

## Implementation Steps

1. Map check invocations and repair ownership across the native and executable Fix entry points for each supported target. Replace nested full gate calls with one external verification loop using the prerequisite's shared pass. Preserve mode-specific scopes and evidence.
2. Route the first blocker to the matching repair agent and require a changed candidate before restarting from the cheapest applicable check. Bound retries and report unfixable or repeated failures. Keep repair agents from starting an inner full gate when invoked by the coordinator.
3. Exercise both entry points in deterministic fixtures. Record the order and count of actual gate and command starts for Markdown-only and source targets, including early and late fixes, valid coverage, missing or insufficient coverage, and bounded failure.

## Verification Checklist

- [ ] Re-read the native and executable Fix entry points and repair agent contracts. Confirm a single pass owner and search those paths for nested full gate invocations.
- [ ] Inspect requested-scope traces for actual rumdl and docs checks with zero suite starts for Markdown-only. Inspect source traces for the required test execution and measured coverage.
- [ ] Confirm repeating failure on unchanged or cycling input stops without further checks. Review command traces for zero Git commit or push operations, including submodule operations.
- [ ] Run the Cortex quality and docs gates and record any entry-point coverage the environment prevents.

## Dependencies

The dependency graph must require completion of `restart-ordered-cortex-commit-checks`, which supplies the ordered server pass, first-blocker diagnostics, fresh restart, Markdown verdict, and measured test evidence.

## Success Criteria

- Both public Fix paths preserve all five target modes and restart the selected scope at its first check after effective repair. No delegated repair triggers a second full verification pass.
- Markdown-only executes the real Markdown checker and applicable docs checks with zero suite invocations. Source modes keep required tests and reject absent or insufficient required coverage evidence.
- A passing candidate completes one proven scoped pass. Failed or stalled work ends with the first blocker and an explicit terminal diagnostic. No path commits or pushes.

## Testing Strategy

Use Arrange, Act, Assert tests and deterministic gate instrumentation at both public Fix boundaries. Assert check and gate starts, repair counts, restart order, measured coverage handling, and zero commit or push operations. Cover current thresholds and applicability for all scopes. Target 95 percent coverage of changed unit-level logic without changing a project threshold.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| The coordinator and a repair agent both start the full suite | Put full pass ownership on the coordinator and assert gate start counts. |
| Fast Markdown repair bypasses docs checks | Use the actual Cortex Markdown verdict and retain applicable docs validation. |
| Skipping duplicate checks weakens source or coverage results | Require genuine completed test and measured coverage evidence for applicable source scopes. |
| Repair repeatedly visits the same inputs | Bound attempts and terminate on unchanged or previously visited candidates. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
