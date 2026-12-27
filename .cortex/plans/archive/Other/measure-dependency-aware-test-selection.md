---
title: "Measure dependency-aware test selection without skipping final tests"
component: "execution"
work_type: investigation
status: DONE
priority: High
created: 2026-12-27
depends_on: ["verify-cortex-runtime-identity"]
execution: agent
acceptance: 1
acceptance_baseline: c4c6e64c4a4e79de30580a33e5aae0549de58d2969d23fc500e942b0f332a244
---

## Measure dependency-aware test selection without skipping final tests

## Goal

Measure whether a test dependency graph can shorten the time to useful feedback for Cortex changes while the complete test suite remains the final reference.

## Context

Cortex already has `TestEvidence`, `swift_test_input_fingerprint`, Swift target and file selection, and reuse of Phase A evidence. The research question concerns individual test definitions and all inputs that could affect their results. Blood separates dependency indexing from selection. Line coverage can identify observed calls but cannot prove that a change has no effect.

This second plan owns a finite observation trial. Use Cortex measurements. No speedup is assumed. Runtime identification belongs to the first plan. Combined protocol failures belong to the third.

## Scope

**in_scope**

- Collect a temporary dependency index and predict test selections for three real Cortex changes. Time the existing full run and the proposed feedback path separately.
- Use the Cortex Python suite for measurements and controlled Swift adapter fixtures to check platform boundaries. Report missed failures, fallback causes, overhead and storage.

**out_of_scope**

- No change to normal selection, final verification, receipts or cache policy. No new mandatory gate, Blood dependency, permanent service or production rollout.
- No TradeWing access, remote host access or dependency on a second machine. Work sequentially in the existing checkout. No worktrees, repository copies, branch changes, resets or historical checkouts, including for tests.

## Approach

Run an opt-in observer against the existing test adapters and gate. Use three real change sets as inputs to the selector. Prefer the plan repair, Swift adapter and workflow changes from `c3765f5c`, `229953cc` and `75bfeb3b` when available. Read changed definitions from Git objects only. Apply each change set as an impact query against the same current code. Label the measurements as current-suite results for historical change sets. They do not establish results for past revisions.

Freeze each prediction before the reference run. Use separate evidence for the selected and full runs. Finish every measured comparison with a fresh, complete run on identical inputs. Keep the ordinary final verification intact.

## Implementation Steps

1. Inspect `src/cortex/tools/execution/swift_test_impact.py`, `swift_commit_tests.py`, `pre_commit_test_reuse.py`, `pre_commit_test_reuse_inputs.py` and the existing test filter path. Record the loaded build, platform, toolchain, test inventory, runner options and input identity for the three cases.
2. In a bounded test harness, map discovered test IDs to reachable definitions and fixtures. Combine static dependencies with observed calls. Track shared setup, dynamic dispatch, resources, configuration, environment, generated and ignored inputs, and file presence. Keep an explicit unknown state. Include new tests. Use both sides of moves and deletions. Choose the full suite when any affected dependency cannot be resolved.
3. For each case record the predicted IDs, selection reasons, index cost and time to first feedback. Use existing Cortex entry points to run the prediction and then the full reference sequentially. Verify actual IDs, options, unchanged inputs and fresh execution. Repeat invalid comparisons on stable inputs. Do not convert a filtered result into full evidence.
4. Exercise small isolated fixtures for a new test, shared dependency, changed configuration, changed toolchain, rename, deletion, changed input outside Git, dynamic call and resource change. Vary Intel and Apple silicon identities in Swift fixtures. Seed a detectable failing test and a failing test outside a deliberately incomplete prediction. Keep injected failures inside the harness.
5. File a bounded report through Cortex with the case inputs, timings, result differences and decision. Record the storage bytes before disposal. Explain any missed failure or invalid run. Recommend further work only if the observed benefit exceeds overhead and there are no unresolved misses. Use standalone `# AI:` comments for non-obvious implementation choices.

## Verification Checklist

- [ ] Step 1. Inspect the three change lists and inventory. Check the recorded revision, platform, toolchain, options and input identity.
- [ ] Step 2. Trace a changed definition through its dependents. Re-read the rules for unknown inputs, absent files, new tests and platform changes.
- [ ] Step 3. Compare predicted IDs, executed IDs and full results. Check that input drift, skipped reference tests or reused evidence invalidate the comparison.
- [ ] Step 4. Re-read each counterexample and confirm the harness detects a deliberately missed failure.
- [ ] Step 5. Recompute the differences from recorded observations. Inspect the report and confirm normal gate behavior and storage cleanup.

## Dependencies

Run after `verify-cortex-runtime-identity` in the requested order. Use its identity evidence when available. No external benchmark, new hardware or deployment is required.

## Success Criteria

- [required] real-changes | Use three distinct real Cortex change sets | Read the report and compare each change list with repository history | Three identifiable cases record the tested revision, host architecture, toolchain, inventory and inputs separately from the historical diff | pass | Queried c3765f5c, 229953cc and 75bfeb3b against the same macOS arm64 checkout. The report records revision, environment, runner options and inventory digests. | [Inputs](../../../analyses/analysis-cortex-dependency-selection-trial-2026-12-27.md#inputs)
- [required] dependency-safety | Make uncertainty explicit | Exercise unresolved dynamic calls, shared setup, resources, absent files and changes outside Git | Each unknown dependency selects the full suite with a recorded reason and coverage alone never excludes a test | pass | Import and call paths reached all 9,668 IDs in every case. Shared fixtures, unresolved calls and unknown paths triggered full scope. The observer kept dynamic and resource inputs explicit. | [Inputs](../../../analyses/analysis-cortex-dependency-selection-trial-2026-12-27.md#inputs)
- [required] boundaries | Check changes in test membership and execution context | Exercise added tests, renamed and deleted inputs, changed configuration, toolchain and simulated Intel and Apple silicon identities | Every affected test is included or the selector falls back to the full suite without reusing incompatible evidence | pass | Controls included new tests and forced full scope for removed tests, both sides of a move, missing inputs, configuration, resources, toolchain and an arm64 to x86_64 identity change. | [Counterexamples](../../../analyses/analysis-cortex-dependency-selection-trial-2026-12-27.md#counterexamples)
- [required] reference | Keep final verification complete | Inspect execution records for all three predictions and fresh full runs on identical inputs | Three valid comparisons show independent full execution and no selected result authorizes a final pass | pass | Three distinct probe jobs and three fresh full jobs matched the frozen IDs and input digests. Each full job executed 9,664 tests with four unchanged conditional exclusions. Every probe remained provisional. | [Reference checks](../../../analyses/analysis-cortex-dependency-selection-trial-2026-12-27.md#reference-checks)
- [required] counterexample | Detect omitted failures | Compare controlled failures inside and outside a deliberately incomplete selection against a full fixture run | The report identifies the omitted failing test by ID and separates injected misses from real observations | pass | The probe caught the injected test_called failure. The comparator identified tests/test_one.py::test_loaded as the omitted failure. All three unmodified references were green. | [Counterexamples](../../../analyses/analysis-cortex-dependency-selection-trial-2026-12-27.md#counterexamples)
- [required] measurement | Account for the entire feedback path | Inspect each case for current full time, index creation or update time, selection time, selected execution time, first feedback time, counts, missed failures, fallback reasons and index bytes | Each measure has units and observed values or an explicit inapplicable reason for full fallback, with no extrapolated speedup | pass | Full gates took 411.073, 355.510, 368.140 s. Each prediction required the full inventory. The report itemizes selection, probe, first result, indexing and storage costs. | [Measured feedback](../../../analyses/analysis-cortex-dependency-selection-trial-2026-12-27.md#measured-feedback)
- [required] decision | Make a bounded recommendation | Review the Cortex report, unchanged default verification and harness tests | A measured positive, negative or inconclusive decision is recorded, the default gate is unchanged and changed code has at least 95% coverage | pass | Keep normal verification unchanged. All three queries reached the complete inventory. The focused gate passed all 26 controls with 220 of 220 changed statements covered. | [Decision](../../../analyses/analysis-cortex-dependency-selection-trial-2026-12-27.md#decision)

## Testing Strategy

Use Arrange, Act, Assert for graph and input classification units, integration through the actual test filter and full reference, and negative cases for input drift, missing IDs, known failures and stale evidence. Use Cortex quality checks. Target at least 95% coverage of changed code with no blanket skips. Separate test harness coverage from evidence about selection quality.

## Risks and Mitigation

| Risk | Mitigation |
|---|---|
| A clean suite hides a missed failure | Check the comparison with isolated failing controls. |
| A warm cache biases the comparison | Record runner state, startup and indexing costs and require fresh full evidence. |
| Instrumentation leaks environment data | Store only bounded identifiers and digests. Remove temporary observations after reporting. |
| Selection adds cost or frequently selects every test | Report the negative finding and finish the trial without changing the gate. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
