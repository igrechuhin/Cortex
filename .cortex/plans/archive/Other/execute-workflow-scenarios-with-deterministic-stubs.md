---
title: "Execute workflow scenarios with deterministic stubs"
component: "workflow-tests"
work_type: infrastructure
status: DONE
priority: Critical
created: 2026-12-25
depends_on: ["enforce-typed-workflow-phase-contracts"]
execution: agent
acceptance: 1
acceptance_baseline: 4bef84c4f11eb43b3cbd70af3bf6be394607361ebcf7bdd03dde84402e979ab7
---

## Goal

Prove the published Do, Commit and Fix control flow through one deterministic scenario harness.

## Context

The comparison identified a test gap. `tests/workflows/test_do_wf.py` checks source text for partial work and review branches. Commit and Fix already execute the published scripts with stubbed agents. This plan owns executable branch coverage and reuses the phase contracts. Persistent resume identity belongs to the next plan.

## Scope

**in_scope**

- Run real workflow control flow with scripted agent and tool outcomes, synthetic artifacts and a deterministic trace.
- Port existing Commit and Fix scenarios to shared helpers and exercise Do behavior beyond source assertions.

**out_of_scope**

- Real model calls, Git side effects, external commands from tested workflows or a new runtime.
- Removing static checks for independent metadata and packaging requirements.

## Approach

Reuse the existing Node harness through the repository test framework. Stub only boundaries and validate responses against the phase contracts. Capture harness faults independently of workflow exceptions so a fallback cannot turn an unexpected call into a pass. Use a preceding `# AI:` comment for non-obvious fault handling.

## Implementation Steps

1. Extract a shared runner and declarative test cases with exact reply queues, call identity and ordering, returned outcome and artifact assertions. Preserve existing Commit and Fix checks.
2. Add Do scenarios for blocked selection, partial implementation and review gaps. Assert the resulting plan disposition and zero forbidden transitions.
3. Add or retain no-progress repair, malformed gate evidence and interrupted finalization cases. Introduce negative self-tests for missing, exhausted and unused scripted replies.

## Verification Checklist

- [ ] Step 1 — Search `tests/workflows/test_commit_wf.py` and `test_fix_wf.py` for duplicated harness logic. Re-read the shared trace checks and compare prior scenario expectations.
- [ ] Step 2 — Search `tests/workflows/test_do_wf.py` for selection, partial and gaps. Re-read executable assertions for each branch and its resulting artifacts.
- [ ] Step 3 — Inspect retry and interruption traces alongside `tests/experience/test_pipeline_resume_integration.py`. Re-read self-tests where the workflow catches a simulated fault.

## Dependencies

Requires `enforce-typed-workflow-phase-contracts`. Use the first plan’s accepted payloads and rejection cases for realistic stub replies.

## Success Criteria

- [required] do-branches | Verify all three Do branches | Execute blocked, partial and gaps-found fixtures | Blocked selection calls no implementer, partial work skips completion review, and gaps reopen work without completion | pass | The public Do script stopped at selection for both blocked responses. Five incomplete attempts skipped review and kept the plan. A gap reopened it with the expected evidence. | [Workflow checks](../../../../tests/workflows/test_do_scenarios.py)
- [required] safety-branches | Enforce terminal behavior | Script an unchanged repair candidate, malformed gate output and interrupted finalization | No extra pass after unchanged repair, no completion after malformed evidence and no duplicate completed effect after recovery | pass | Unchanged Commit and Fix repairs stopped retries. Three malformed suite responses failed before cleanup. Interrupted Do finalization stopped before verification and resumed without repeating code. | [Workflow checks](../../../../tests/workflows/test_fix_wf.py)
- [required] trace | Verify exact execution | Match ordered calls, zero counts, returned outcomes and fixture artifact contents on all three workflows | Every scenario matches its expected trace and artifacts with no external effects | pass | All 199 selected tests passed with zero skips. The shared runner matched ordered calls, roles, terminal results and in-memory artifacts for Do, Commit and Fix. | [Workflow checks](../../../../tests/workflows/scenarios.py)
- [required] faults | Detect defective fixtures | Exercise missing, exhausted and unexpectedly unused replies including a caught error | Each harness fault fails the case independently of workflow recovery | pass | The fixture tests detected missing, exhausted, unused, mismatched and caught calls and stale artifacts. An intentional cleanup exception remained distinguishable from a fixture error. | [Workflow checks](../../../../tests/workflows/test_scenario_faults.py)
- [required] mcp-restart | Exercise the public resume path across a real MCP server restart | Use a real MCP client with deterministic boundary stubs to complete one inert effect and interrupt one unfinished step, disconnect, then attach a fresh server process to the same isolated fixture using current public operations | The new process recovers the completed phase and identifies only the unfinished step for continuation without requiring future recovery features | pass | Two separate Cortex stdio processes opened the same isolated fixture. Public resume returned select, code and review as complete with only finalize still running and no projection mismatch. | [Workflow checks](../../../../tests/workflows/test_mcp_restart.py)
- [required] restart-counts | Prove restart execution counts | Record the stub trace before disconnect, after reconnection and after explicit continuation | The completed effect runs once in total, the unfinished step has one initial attempt and one continuation, reconnection alone launches nothing and real workflow effects and model calls stay at zero | pass | The code effect ran once and Finalize had one initial attempt and one explicit continuation. The public log and stub trace stayed unchanged on reconnect. No real workflow effects or model calls ran. | [Workflow checks](../../../../tests/workflows/test_mcp_restart.py)

## Testing Strategy

Exercise runner primitives and complete scripted branches, including mismatched call order and stale artifacts. Keep the real workflow scripts under test and require the scenario suite to execute. Use Arrange, Act, Assert for unit, integration and negative cases. Target at least 95% changed-code coverage. Run the Cortex quality gate, retain evidence for each required check and avoid blanket skips. Work sequentially in the existing checkout. Use isolated fixtures without additional checkouts or Git worktrees.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Mock behavior drifts | Use real contract shapes and check them at the boundary. |
| A fallback catches an unexpected call | Assert a separate harness fault record after the workflow returns. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._

### 2026-12-25T11:03:58Z — agent

## Acceptance criteria added

- [required] mcp-restart | Exercise the public resume path across a real MCP server restart | Use a real MCP client with deterministic boundary stubs to complete one inert effect and interrupt one unfinished step, disconnect, then attach a fresh server process to the same isolated fixture using current public operations | The new process recovers the completed phase and identifies only the unfinished step for continuation without requiring future recovery features
- [required] restart-counts | Prove restart execution counts | Record the stub trace before disconnect, after reconnection and after explicit continuation | The completed effect runs once in total, the unfinished step has one initial attempt and one continuation, reconnection alone launches nothing and real workflow effects and model calls stay at zero

## Reason

Add the requested DFL 0.6 restart scenario across two real MCP server processes using current public recovery behavior.
