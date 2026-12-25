---
title: "Bind pipeline resume to workflow identity"
component: "pipeline-resume"
work_type: feature
status: DONE
priority: High
created: 2026-12-25
depends_on: ["execute-workflow-scenarios-with-deterministic-stubs"]
execution: agent
acceptance: 1
acceptance_baseline: ef5af9a709a643c82cee85e44127143d7dbec16f516a2e87a9f4940ef006097a
---

## Goal

Allow an interrupted pipeline to resume only when its recorded workflow identity and evidence still justify the proposed continuation.

## Context

Cortex already reconstructs completed phases in `src/cortex/experience/resume.py` and protects ordered commits with receipts. The requested recovery improvement adds the exact loaded workflow, prompt dependencies, decisions and attempt history. This plan owns durable recovery semantics. Later views consume them without running work.

## Scope

**in_scope**

- Persist a versioned identity for each run with loaded source digests, resolved targets and effective execution settings.
- Record stable logical step IDs, attempts, decision outcomes, evidence references and remaining retry budgets per run.

**out_of_scope**

- Copying prompts, model outputs, commands or sensitive content into a second journal.
- Relaxing current ownership, timeouts, expiry, commit receipts, plan acceptance or authorization checks.

## Approach

Extend the existing local experience store and resume planner. Persist decisions with their evidence at the transition boundary. Check canonical dependency targets and digests, selected plan or candidate identity, and current authority before honoring a recorded skip. Keep old records inspectable. Refuse unsafe continuation explicitly and reconcile uncertain effects before any retry. Document non-obvious replay rules with preceding `# AI:` comments.

## Implementation Steps

1. Version the run metadata and capture the actually loaded workflow, prompts and relevant settings at execution time. Keep runs isolated and avoid storing sensitive source text.
2. Record each decision and attempt using a stable step ID and separate ordinal. Retain the remaining budget and original timeout across restarts, including failed and interrupted attempts.
3. Validate identity and evidence in the existing resume flow before adoption or skipping work. Return specific refusal reasons for drift, missing proofs, legacy ambiguity, exhausted budgets and uncertain effects.

## Verification Checklist

- [ ] Step 1 — Inspect `src/cortex/experience` models, storage and recorder changes. Compare stored identities for two runs with different loaded prompts.
- [ ] Step 2 — Search `tools/session/pipeline_handoff_io.py` and `experience/frontier.py` for phase events. Re-read crash and retry scenarios against their recorded transitions.
- [ ] Step 3 — Trace `pipeline_handoff_resume.py` through `experience/resume.py` and `pre_commit_ordered_receipt.py`. Re-read owner, candidate and already-applied recovery tests.

## Dependencies

Requires `execute-workflow-scenarios-with-deterministic-stubs`. The scenario harness supplies deterministic interruptions and traces against the validated handoff outcomes.

## Success Criteria

- [required] source-drift | Reject unverified continuation | Change a loaded prompt, workflow or canonical target and supply corrupt or legacy metadata | Each unsafe case returns a specific refusal with zero repeated effects | pass | Changed or missing prompts, schema dependencies, canonical targets and corrupt metadata prevent resume. Unrelated files leave identity intact. | [source-drift checks](../../../../tests/experience/test_workflow_identity.py)
- [required] attempt-history | Preserve decisions and budgets | Interrupt a bounded retry loop and restart twice | Step identity remains stable, attempt IDs are distinct, decisions match evidence and neither retry budget nor timeout resets | pass | Two MCP restarts preserved one step ID, different attempt IDs, 2 then 1 retries, and a decreasing time allowance. | [attempt-history checks](../../../../tests/workflows/test_mcp_restart.py)
- [required] safe-resume | Recover the exact interrupted run | Simulate crashes at phase boundaries and after a committed effect through the public resume operation | Completed work stays single and only the verified unfinished step can continue | pass | Public resume continued only unfinished Finalize. The completed effect occurred once and an existing output blocked retry. | [safe-resume checks](../../../../tests/workflows/test_mcp_restart.py)
- [required] authority | Preserve existing guards | Exercise ownership, expiry, changed candidate and conflicting receipt scenarios | No foreign adoption, stale skip or unauthorized mutation occurs | pass | Foreign ownership, expiry, changed candidates, missing claims and inconsistent projections refused continuation. | [authority checks](../../../../tests/experience/test_workflow_recovery.py)
- [required] interrupted-state | Represent interruption separately from success and failure | Disconnect a running worker and compare its lifecycle and restart behavior with failed and completed controls | Interrupted is visible as its own state and a disconnect or reconnect never automatically launches a replacement | pass | A live worker stayed running. After disconnect its recorded state became interrupted without another invocation. Failure, completion and deferred outcomes stayed distinct. | [interrupted-state checks](../../../../tests/experience/test_workflow_recovery.py)
- [required] resume-boundary | Continue only the verified original run | Request resume with workers still active, effects unresolved, then workers confirmed stopped and effects reconciled | Unsafe requests refuse execution and eligible continuation retains the same run ID, verified work, remaining retry budget and timeout | pass | Active workers, unknown effects, changed targets and exhausted budgets were refused. A stopped worker with an absent declared output retained run identity and remaining budget. | [resume-boundary checks](../../../../tests/experience/test_workflow_recovery.py)
- [required] fresh-rerun | Start a deliberately new run | Repeat initialization, then request a fresh rerun with and without a newly established scope and authorization | Initialization is idempotent, missing authority or scope blocks the rerun and an authorized rerun gets a new ID with no inherited approvals or completion claims while the prior run remains intact | pass | Repeated init kept the same run. A controlled host policy granted one fresh scope with separate IDs, empty phases and no inherited approval. A different selection was refused. | [fresh-rerun checks](../../../../tests/experience/test_workflow_recovery.py)
- [required] inspect-boundary | Permit inspection independently of execution | Compare ownership, run state and invocation counts before and after inspecting an interrupted run | Inspection makes no claims, launches or mutations and leaves timeline rendering to the run history plan | pass | Passive inspection preserved the registry, manifest, event log and unbound connection. No step or ownership claim ran. | [inspect-boundary checks](../../../../tests/experience/test_workflow_recovery.py)

## Testing Strategy

Use the shared workflow harness, persisted store fixtures and injected interruption points. Include missing sources, identical bytes at a moved target, evidence drift and unrelated file changes. Use Arrange, Act, Assert for unit, integration and negative cases. Target at least 95% changed-code coverage. Run the Cortex quality gate, retain evidence for each required check and avoid blanket skips. Work sequentially in the existing checkout. Use isolated fixtures without additional checkouts or Git worktrees.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| A restart replays a mutation | Require independent proof of unapplied effect or refuse a retry. |
| Fingerprinting unrelated files invalidates valid work | Bind only actual workflow dependencies and relevant run inputs. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._

### 2026-12-25T11:04:20Z — agent

## Acceptance criteria added

- [required] interrupted-state | Represent interruption separately from success and failure | Disconnect a running worker and compare its lifecycle and restart behavior with failed and completed controls | Interrupted is visible as its own state and a disconnect or reconnect never automatically launches a replacement
- [required] resume-boundary | Continue only the verified original run | Request resume with workers still active, effects unresolved, then workers confirmed stopped and effects reconciled | Unsafe requests refuse execution and eligible continuation retains the same run ID, verified work, remaining retry budget and timeout
- [required] fresh-rerun | Start a deliberately new run | Repeat initialization, then request a fresh rerun with and without a newly established scope and authorization | Initialization is idempotent, missing authority or scope blocks the rerun and an authorized rerun gets a new ID with no inherited approvals or completion claims while the prior run remains intact
- [required] inspect-boundary | Permit inspection independently of execution | Compare ownership, run state and invocation counts before and after inspecting an interrupted run | Inspection makes no claims, launches or mutations and leaves timeline rendering to the run history plan

## Reason

Extend recovery with the requested DFL 0.6 distinction between interruption, passive inspection, same-run resume and an explicitly authorized fresh rerun.

## Partial Progress Log

- 2026-12-25: Implemented workflow identity, durable attempts, passive inspection, exact resume and fresh runs. The Fix phase bounded owner lookup, fixed standalone imports, and passed 9,502 tests with four skips and all three documentation checks. Review the eight criteria and finalize after the implementation gate retry limit. — files: docs/api/tools.md, src/cortex/experience/resume.py, src/cortex/experience/schema.py, src/cortex/experience/workflow_attempt.py, src/cortex/experience/workflow_history.py, src/cortex/experience/workflow_identity.py, src/cortex/experience/workflow_recovery.py, src/cortex/tools/session/pipeline_handoff.py, src/cortex/tools/session/pipeline_handoff_io.py, src/cortex/tools/session/pipeline_handoff_resume.py, src/cortex/tools/session/pipeline_handoff_session.py, src/cortex/tools/session/workflow_rerun.py, tests/experience/test_experience_resume.py, tests/experience/test_pipeline_resume_integration.py, tests/experience/test_workflow_attempt.py, tests/experience/test_workflow_identity.py, tests/experience/test_workflow_recovery.py, tests/integration/test_runtime_state_protocol.py, tests/tools/pipeline_handoff_test_support.py, tests/tools/test_pipeline_handoff_concurrent_runs.py, tests/tools/test_pipeline_handoff_identity_units.py, tests/workflows/test_mcp_restart.py, src/cortex/core/pipeline_state.py, src/cortex/experience/encoder.py
