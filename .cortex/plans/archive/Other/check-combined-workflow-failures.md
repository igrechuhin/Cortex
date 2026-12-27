---
title: "Check Cortex recovery across combined workflow failures"
component: "workflows"
work_type: investigation
status: DONE
priority: Medium
created: 2026-12-27
depends_on: ["measure-dependency-aware-test-selection"]
execution: agent
acceptance: 1
acceptance_baseline: b056728f2e97c6631d5a3be60f72a27c54d2c20a62a76e47945b5e7d0725cea3
---

## Check Cortex recovery across combined workflow failures

## Goal

Determine whether a bounded model of combined Cortex workflow failures detects protocol defects that the current tests miss.

## Context

Cortex has deterministic workflow scenarios and integration tests for worker ownership, restart, interrupted calls, stale evidence and commit recovery. The question is whether sequences of these events can violate three guarantees. Only the current owner may finalize an attempt. A receipt from a previous attempt cannot certify a new attempt. A commit requires all mandatory phases for its candidate.

This third plan owns the recovery experiment and a decision on its value. It follows the runtime and test selection work in the requested order. A negative result in the selection experiment does not prevent this study.

## Scope

**in_scope**

- Inventory existing tests against the three guarantees. Build a small test-only state model and compare its predictions with existing Cortex protocol handlers using controlled effects.
- Explore bounded event sequences and preserve reproducible examples of disagreements. Check deliberate faults against the baseline and the proposed model.

**out_of_scope**

- No new default quality check, permanent framework, external model checker, Blood dependency, protocol rewrite or automatic remediation.
- No TradeWing operations, real commits, pushes or external side effects. Work in the existing main checkout only. Do not create Git worktrees or additional checkouts, including for fixtures.

## Approach

Represent two logical clients, one run, at most two attempts, one staged candidate and a possible replacement. Track the current owner, worker status, deadline, required phases, receipt identity and observed commit count. Enumerate distinct states in stable breadth-first order up to eight events per trace and 5000 distinct states. Report any limit reached. A bounded search cannot establish unrestricted correctness.

Use the existing protocol for comparison. Replace the clock, process outcomes and Git effects at their boundaries. Observe the commit request without creating a commit. Model a valid ownership transfer only after the existing adoption requirements hold. Distinguish replay of a published result from authorization to repeat an effect.

## Implementation Steps

1. Map the three guarantees to existing assertions in `tests/unit/test_quality_workspace_ownership.py`, `test_quality_workspace_recovery.py`, `test_pre_commit_final_tree.py`, `test_pre_commit_ordered_recovery.py`, `tests/tools/test_phase_result_publication.py` and `tests/workflows/test_mcp_restart.py`. Record the current outcomes through Cortex using safe cases in the existing checkout. Distinguish inspected tests from executed tests.
2. Define an independent transition table for claim, start, phase completion, interruption, timeout, owner loss, adoption, retry, receipt arrival and commit request. Use `src/cortex/experience/workflow_recovery.py`, `src/cortex/tools/execution/pre_commit_workspace.py` and `pre_commit_ordered_receipt.py` as protocol anchors. Record the expected refusal or allowed effect of each transition.
3. Reuse `tests/workflows/scenarios.py` and existing public MCP fixtures. Drive the real handlers with isolated, deterministic inputs. Include competing claims, a lost reply after completion, timeout followed by adoption and retry, a late old receipt after retry, and candidate drift before a commit request. Exercise both valid and rejected transitions.
4. Compare owner, attempt, phase evidence and effect counts after each action. Record visited states, transitions, reached cases and bound limits. Save the shortest observed mismatch trace and replay it twice with identical inputs. Use isolated fault injection to permit foreign completion, accept an old receipt or ignore a missing required phase. Require the intended failure for each control. Never modify production code to inject faults.
5. File a Cortex report with baseline coverage, bounded results, real discrepancies, injected controls, replay evidence, execution cost and a recommendation. Recommend a permanent check only if the comparison demonstrates additional detection. Record defects separately from simulated faults. Document non-obvious test decisions in standalone `# AI:` comments.

## Verification Checklist

- [ ] Step 1. Re-read the named assertions. Record which sequences already run together and where mocks replace actual effects.
- [ ] Step 2. Review the transition table against the three guarantees and the ownership transfer rules. Check finiteness and independent expected outcomes.
- [ ] Step 3. Trace each required sequence to a real handler. Verify that no Git write or external operation can execute.
- [ ] Step 4. Check state counts, reached transitions, control failures and replay equivalence. Flag any missing case or incomplete search.
- [ ] Step 5. Compare the report with the baseline and observed traces. Confirm the default gate and production protocol remain unchanged.

## Dependencies

Run after `measure-dependency-aware-test-selection` for scheduling only. Reuse existing Cortex fixtures. No particular speedup, operator action or external deployment is required.

## Success Criteria

- [required] baseline | Identify current coverage before adding a check | Read the test inventory and baseline observations | Each guarantee maps to concrete assertions and a recorded executed or inspected status with any uncovered combinations named | pass | Before the study, 16 existing cases passed in job 857fcd595db6. The inventory distinguishes five executed modules from one inspected module and identifies combinations outside the sample. | [Recovery study](../../../analyses/analysis-cortex-workflow-recovery-study-2026-12-27.md#baseline)
- [required] exploration | Exercise finite event combinations | Inspect deterministic traversal counts and replay the named sequences through the handlers | The report includes both clients, interrupted replies, timeout, retry, delayed receipts and candidate drift, with state counts and all limits disclosed | pass | At depth eight, breadth-first search compared 129 transitions over 44 states and 19 event labels. Six states remained unexpanded. Named traces include two clients, lost responses, timeout, retry, delayed evidence and drift. | [Recovery study](../../../analyses/analysis-cortex-workflow-recovery-study-2026-12-27.md#bounded-results)
- [required] owner | Check completion authority | Compare an authorized completion with a competing client and a previous owner after valid transfer | Unauthorized completion is refused or a reproducible protocol discrepancy is recorded, and the injected foreign completion is detected for that reason | pass | Current-owner completion succeeded. The other client and the previous owner after transfer were refused. The foreign-owner control incorrectly completed attempt one on the third event and was detected. | [Recovery study](../../../analyses/analysis-cortex-workflow-recovery-study-2026-12-27.md#fault-injection-and-replay)
- [required] attempts | Separate receipt identity from result replay | Deliver a valid reply twice, then deliver the old receipt after retry | Replay causes no duplicate effect and the old receipt cannot certify the new attempt, or a reproducible discrepancy is recorded, and the old-receipt control is detected | pass | Lost-response replay preserved the evidence and caused no duplicate effect. After transfer and retry, attempt two rejected attempt one's result. The control accepted it on event seven and was detected. | [Recovery study](../../../analyses/analysis-cortex-workflow-recovery-study-2026-12-27.md#fault-injection-and-replay)
- [required] prerequisites | Check required phase evidence before a commit | Omit each mandatory phase in turn, change the candidate and compare with a complete case using inert Git effects | Only the complete matching case can request one commit or a reproducible discrepancy is recorded, and the missing-phase control is detected | pass | Only a complete matching case invoked the inert writer once. Each missing phase and a changed candidate prevented it. The missing-phase control was detected for each omission. | [Recovery study](../../../analyses/analysis-cortex-workflow-recovery-study-2026-12-27.md#fault-injection-and-replay)
- [required] replay | Verify fault detection and reproducibility | Replay one reduced trace for each control and each observed discrepancy twice | The same action triggers the same invariant failure on both replays and unrelated failures do not count as detection | pass | Two fresh replays of each reduced fault trace reproduced the same event and expected and observed states. Restoring the ordinary decision cleared each failure. No genuine difference required replay. | [Recovery study](../../../analyses/analysis-cortex-workflow-recovery-study-2026-12-27.md#fault-injection-and-replay)
- [required] usefulness | Quantify the additional benefit | Compare baseline detections, model detections, uncovered states, runtime and test evidence | The report distinguishes genuine and injected failures, records a supported decision including no added value when appropriate, and confirms unchanged default checks and at least 95% coverage of changed code | pass | In job 063938dceaad all 25 cases passed. The nine study bodies took 4.241 seconds and covered 468 of 470 changed statements. The sample reached none of three fault sites. The study detected all three with no real mismatch. Keep exploration optional. | [Recovery study](../../../analyses/analysis-cortex-workflow-recovery-study-2026-12-27.md#cost-and-reproduction)

## Testing Strategy

Use Arrange, Act, Assert for pure state transitions, negative controls and deterministic trace replay. Use public MCP integration fixtures in empty temporary directories for representative cases, with a controlled clock and inert effects. Run through Cortex quality checks. Target at least 95% coverage of changed test support code without blanket skips. Report incomplete exploration explicitly.

## Risks and Mitigation

| Risk | Mitigation |
|---|---|
| The model repeats a production mistake | Derive expectations from the three guarantees and compare them with observed handler effects. |
| State limits hide an important case | Run the named traces separately and disclose cutoffs and unreached states. |
| A broken fixture appears to detect a bug | Require the specific failing invariant and a matching successful control. |
| The study duplicates an existing check | Compare detections and cost before proposing any permanent addition. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
