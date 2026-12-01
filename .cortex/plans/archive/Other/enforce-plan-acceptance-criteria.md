---
title: "Enforce plan acceptance criteria"
component: planning
work_type: feature
status: DONE
priority: High
created: 2026-12-01
depends_on: []
execution: agent
acceptance: 1
acceptance_baseline: ea770906a03054f6fd357475bd31794b5d311bdb24d264fa232b39e36aae5ee6
---

## Goal

Require defined acceptance criteria before a new Cortex plan becomes ready and successful evidence for every mandatory criterion before Cortex closes it.

## Context

Each mandatory requirement needs an agreed check and expected outcome before implementation. Capture the observed outcome and evidence for each requirement at closure. The requirement owner and agent review the substance of the evidence. Cortex validates the record's structure and explicit numeric thresholds. The project takes inspiration from the principle of setting and checking clear quality criteria described by [GOST R 58049-2017](https://protect.gost.ru/gost/details/4183a5cf-a3af-4e95-97bd-c7bb4bb27063).

## Scope

**in_scope**

- Compact criteria and evidence in the existing plan headings, with one row sufficient for a small plan.
- Readiness and verified completion for newly created plans in both planning modes.
- Existing plan lifecycle routes, criterion revisions, legacy behavior and one real plan demonstration.

**out_of_scope**

- Bulk changes to existing plans, aviation-standard conformance and automated judgment of evidence quality.
- TradeWing, Git commits, publication and deployment.

## Approach

Version the acceptance record for new plans and use its required rows as the source of truth for lifecycle checks. Each required row identifies the requirement, the check and the expected result. At completion, it also records the outcome, the observed result and a link to evidence. State recommendations separately from mandatory checks.

Apply shared validation at readiness and each completion path. Record criterion revisions and reasons while preserving the requirement applicable to work already assessed. When evidence fails, preserve the current execution owner so the agent can repair the work and retry.

## Implementation Steps

### Step 1. Define the acceptance record and readiness checks

Document the compact row in the planning workflow. Adopt the new record when creating a plan in either mode. Check the record when Cortex evaluates readiness or selects executable work.

### Step 2. Guard completion and revisions

Require successful evidence before marking a plan done or moving it to the completion archive. Cover equivalent closure routes, including status repair and completion recovery. Keep criterion revisions attributable and preserve the baseline applicable to completed work.

### Step 3. Verify lifecycle behavior

Exercise the public plan interfaces against positive, negative and legacy cases. Use this plan to demonstrate registration, implementation, evidence recording and archival. Run the Cortex quality and documentation gates.

## Verification Checklist

- Step 1. Search plan creation, graph and registration code for readiness decisions. Re-read the plan guidance and check both creation modes.
- Step 2. Search lifecycle code for DONE transitions and completion archive writes. Re-read the guards and verify that rejection preserves plan files, roadmap state and execution ownership.
- Step 3. Review regression assertions, gate results and the archived plan returned by the public tools.

## Dependencies

None.

## Success Criteria

- [required] readiness | New plans have checkable mandatory criteria before READY or Do selection | Exercise fast-forward and staged creation and query the plan graph and registration tool | Missing or incomplete mandatory rows block readiness and execution. One complete row allows an otherwise eligible plan to run. | pass | Fast-forward and staged fixtures enforced readiness. The live plan was excluded before sealing and appeared in READY and Do candidates after registration. | [MCP readiness tests](../../../../tests/integration/test_plan_acceptance_protocol.py#L151)
- [required] closure | Every mandatory criterion has a successful observed result and a link to evidence before DONE or completion archival | Exercise complete, register, bulk completion archive, status repair and recovery through the public lifecycle and integration tests | Incomplete and failing evidence cannot produce or retain a completed result. Complete evidence permits the intended transition. | pass | The live complete operation refused missing proof without changing the plan hash or roadmap row. Protocol cases also verified archive, status repair, and completion retry guards. | [MCP completion and archive tests](../../../../tests/integration/test_plan_acceptance_protocol.py#L250)
- [required] numeric-threshold | A mandatory threshold applies independently of the project gate | Run a fixture with green project checks and a mandatory minimum of 95% against 94.4% and 95% | Cortex rejects 94.4%, accepts 95% and does not gate on a recommendation. | pass | The fixture declared a green project gate. Cortex refused 94.4% against a mandatory 95% minimum and accepted 95% while the recommendation had no result. | [Numeric threshold protocol test](../../../../tests/integration/test_plan_acceptance_protocol.py#L250)
- [required] revision-and-retry | Criterion edits preserve history and a reason, and failed verification preserves agent ownership | Verify revision history and retry an agent-owned fixture after a failing result | The applicable threshold survives a retroactive weakening attempt, and a repaired result can close the same agent-owned plan. | pass | The tests preserved draft and additive revision history with reasons, refused an attempt to lower a sealed threshold, and closed the agent-owned fixture after corrected evidence. | [Acceptance revision tests](../../../../tests/unit/test_plan_acceptance.py#L96)
- [required] legacy-and-demo | Existing plans keep their lifecycle and this plan demonstrates the new contract | Exercise a legacy fixture and verify the live roadmap registration and archive read-back for this plan | Legacy plans still read, run and archive. This plan closes with evidence for each required criterion. | pass | The unmarked fixture registered, remained eligible for Do, and was archived by the legacy route. The live acceptance plan was registered, sealed, and supplied with five criterion results. | [Legacy and versioned archive test](../../../../tests/integration/test_plan_acceptance_protocol.py#L282)

## Testing Strategy

Use targeted unit and integration tests with arrange, act and assert stages. Cover malformed and missing records, numeric boundaries, alternatives to the primary completion tool, retries and legacy compatibility. Target 95% coverage of the changed validation logic as a recommendation. The project quality gate uses its configured threshold.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Older plans lose eligibility | Apply the new record only to versioned plans and test legacy lifecycle routes. |
| An alternate close path bypasses evidence | Share the acceptance check and exercise all completion entry points. |
| A threshold changes after a failed check | Preserve applicable definitions with revision history and require the original evidence before closure. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
