---
title: "Enforce typed workflow phase contracts"
component: "pipeline-handoff"
work_type: fix
status: DONE
priority: Critical
created: 2026-12-25
depends_on: []
execution: agent
acceptance: 1
acceptance_baseline: 88a78ebc9c40b7d7a900d2c76e1187a8fb0fb615397ebbaa88fae5cd332aa2af
---

## Goal

Make a validated phase contract the sole source of a successful workflow transition.

## Context

The requested DFL-inspired reliability work starts with explicit inputs, outputs and outcomes. In `src/cortex/tools/session/pipeline_handoff_io.py`, unknown statuses can become completed and feed `experience/frontier.py`. In `tools/skill_pack/operations.py`, condition errors return true and absent inputs can disappear. This plan owns the contract boundary. Scenario tests across workflows and resume identity follow separately.

## Scope

**in_scope**

- Validate phase-specific inputs, results, explicit outcome aliases and required evidence for built-in workflows. Keep legacy task and configuration writes separate.
- Check declared skill-pack producers, operation availability and conditions against the actual registry. Derive agent-facing field guidance from the contract.

**out_of_scope**

- Changing the public tool count, introducing a workflow language, or running DFL.
- Rewriting historical records or treating proof of publication as proof of completed work.

## Approach

Use typed Pydantic models and internal enums shared by producers and consumers. Preserve accepted legacy success aliases where unambiguous. Reject malformed or unknown terminal states before any success event. Keep running and failed outcomes distinct. Permit only documented predicates with explicit missing-value behavior. Explain non-obvious compatibility choices with a preceding `# AI:` comment.

## Implementation Steps

1. Inventory actual callers and response variants. Define required fields and allowed states per phase and generate concise field guidance from the same definitions.
2. Validate requests before publication and enforce the same outcome semantics in the result file, event stream and resume projection. Preserve exact replay, config-only routing and verification of existing receipts.
3. Validate bundled workflows before dispatch. Check producer availability on each continuing path, actual tool and argument bindings, and predicates. Repair incompatible shipped declarations or mark them unavailable with a precise reason.

## Verification Checklist

- [ ] Step 1 — Search `src/cortex/tools/session` and `docs/api/tools.md` for handoff writes and aliases. Re-read the contract definitions alongside their generated guidance.
- [ ] Step 2 — Trace `op_write_result` through `pipeline_handoff_publication.py`, `experience/recorder.py` and `experience/frontier.py`. Compare publication, replay and resume observations.
- [ ] Step 3 — Compare `resources/skills` manifests with the registry in `tools/skill_pack/operations.py`. Re-read the quality and evaluation cases without registry overrides.

## Dependencies

No prerequisite plan. Existing phase receipts, commit authorization and acceptance checks stay authoritative.

## Success Criteria

- [required] outcomes | Prevent false completion | Send failed, error, missing, malformed, unknown and running results through the public handoff and inspect resume | No invalid or unfinished case enters completed phases | pass | Public writes refused missing, malformed and unknown outcomes. Failed, error, running and incomplete results never entered completed phases in the resume projection. | [Outcome and resume tests](../../../../tests/tools/test_phase_contracts.py)
- [required] compatibility | Preserve supported traffic | Exercise valid aliases, task and config writes, and receipt replay | Valid results advance once, config never completes a phase and conflicting replay remains refused | pass | Fresh MCP stdio accepted six success aliases, routed assignments and configuration to tasks, accepted exact replay and refused changed payloads. Legacy receipts remained unchanged. | [Receipt replay tests](../../../../tests/tools/test_phase_result_publication.py)
- [required] bindings | Validate workflow wiring before dispatch | Check shipped manifests and fixtures with missing tools, skipped producers and invalid conditions | Every executable path resolves its requirements and invalid paths make zero tool calls with explicit diagnostics | pass | The installed registry accepted quality recovery and rejected three incompatible shipped workflows before dispatch. Invalid inputs, missing producers and unsupported predicates made zero calls. | [Workflow binding tests](../../../../tests/tools/test_skill_pack_bindings.py)
- [required] guidance | Align instructions with validation | Compare generated field guidance with the active model definitions | Required fields and allowed outcomes agree for every supported contract | pass | The contract operation matched required fields and outcome aliases from the active phase definitions across all five workflows. | [Contract guidance tests](../../../../tests/tools/test_phase_contracts.py)

## Testing Strategy

Cover parser variants and conditional producers, then exercise real MCP routing with isolated state and inspect both successful and refused publications. Use Arrange, Act, Assert for unit, integration and negative cases. Target at least 95% changed-code coverage. Run the Cortex quality gate, retain evidence for each required check and avoid blanket skips. Work sequentially in the existing checkout. Use isolated fixtures without additional checkouts or Git worktrees.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Legacy payloads stop working | Inventory accepted callers before tightening validation and retain explicit adapters. |
| A valid receipt masks failure | Check execution evidence independently of receipt identity. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._

## Partial Progress Log

- 2026-12-25: Validated handoff evidence, separated tasks and configuration, exposed contract guidance and preserved replay. All 381 selected tests passed. The third focused gate flagged one overlong fixture. Step 3 still requires skill-pack binding and predicate validation. — files: docs/api/tools.md, src/cortex/experience/recorder.py, src/cortex/tools/session/pipeline_handoff.py, src/cortex/tools/session/pipeline_handoff_io.py, tests/experience/test_pipeline_handoff_recording.py, tests/experience/test_pipeline_resume_integration.py, tests/integration/test_gate_feedback_loop.py, tests/test_mcp_regression.py, tests/tools/test_phase_result_interruptions.py, tests/tools/test_phase_result_isolation.py, tests/tools/test_phase_result_missing_preconditions.py, tests/tools/test_phase_result_publication.py, tests/tools/test_pipeline_handoff.py, tests/tools/test_pipeline_handoff_concurrent_runs.py, tests/tools/test_pipeline_handoff_config_keys.py, tests/tools/test_pipeline_handoff_event_log.py, tests/tools/test_pipeline_handoff_extended.py, tests/tools/test_pipeline_handoff_race.py, tests/tools/test_pipeline_handoff_session_persistence.py, tests/tools/test_pipeline_phase_resume.py, tests/unit/test_pipeline_handoff_path_safety.py, tests/unit/tools/test_pipeline_handoff_event_log.py, tests/unit/tools/test_pipeline_handoff_resume_op.py, tests/unit/tools/test_pipeline_phase_resume.py, src/cortex/tools/session/phase_contracts.py, src/cortex/core/phase_outcomes.py, tests/tools/test_phase_contracts.py
