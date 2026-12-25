---
title: "Preview Do and Commit decisions"
component: "workflow-preview"
work_type: feature
status: DONE
priority: High
created: 2026-12-25
depends_on: ["bind-pipeline-resume-to-workflow-identity"]
execution: agent
acceptance: 1
acceptance_baseline: 9c86dfa86c1afbde9d8467a1fafdb67da5a1517299ded93d8ef9e8abca3687fe
---

## Goal

Provide a read-only preview of the decisions Cortex would make for the current Do or Commit request.

## Context

The requested preview should explain expensive or blocked work before execution. `src/cortex/tools/plans/plan_graph.py` orders eligible work and `tools/execution/pre_commit_ordered.py` selects checks. This plan owns the prospective view and its reason format. The next plan displays historical outcomes separately.

## Scope

**in_scope**

- Expose a documented preview option for Do and Commit through the existing MCP surface and corresponding command instructions.
- Report scope, prerequisites, branch reasons, unknowns, expected side effects and authorization limits in structured and compact text views.

**out_of_scope**

- Executing agents or checks, creating a run or checkpoint, changing files, staging, committing or publishing.
- Predicting outcomes, granting authority, reserving the next plan or adding a workflow interpreter.

## Approach

Share pure decision functions with execution and reuse the versioned workflow identity and decision fields. Take a passive snapshot and distinguish observed inputs, conditional steps and unresolved information. Render an explicit unavailable reason when an answer requires mutation. Recompute before execution. Add a preceding `# AI:` comment for any non-obvious read-only constraint.

## Implementation Steps

1. Define a typed preview response with workflow identity, reason, evidence source, conditional status and side effects. Route preview before initialization, mutation and ordinary workflow execution.
2. Expose Do selection using the real graph, roadmap order, sticky partial work, execution ownership, holds, run-local exclusions and acceptance requirements. Explain an empty selection.
3. Expose Commit preparation scope and staged paths, documentation versus full checks, test selection, reuse or fallback reasons and separate push authority. Document both command previews and the matching MCP calls.

## Verification Checklist

- [ ] Step 1 — Trace preview routing from the existing entry point. Search for stateful initialization, progress writes and run adoption, then re-read the mutation guards.
- [ ] Step 2 — Compare previews with `plan_graph.py` selection and graph fixtures. Inspect blocked and held explanations and the selected acceptance checks.
- [ ] Step 3 — Compare `pre_commit_ordered.py`, `pre_commit_documentation.py` and test-selection logic with the rendered steps. Re-read public usage examples and no-write tests.

## Dependencies

Requires `bind-pipeline-resume-to-workflow-identity`. Use the resume plan’s identity and decision metadata so preview and subsequent execution can be compared on the same inputs.

## Success Criteria

- [required] do-parity | Explain real selection | Compare preview with the ordinary selector on ordered, partial, excluded, blocked and empty fixtures | Same eligible plan or empty result with accurate reasons and acceptance conditions | pass | Preview matched plan graph ordering, partial priority, holds, operator ownership, exclusions, dependencies and empty results. | [workflow preview tests](../../../../tests/workflows/test_workflow_preview.py)
- [required] commit-parity | Explain scoped checks | Compare preview with instrumented routing for mixed, documentation-only, empty and fallback cases | Scope and known check choices match, unknowns are explicit and publishing requires separate authority | pass | Ordered worker routes matched for verified Markdown, mixed changes, missing blobs and source changes. Empty preparation, Swift fallback, scope and separate push authority were verified. | [commit preview tests](../../../../tests/workflows/test_commit_preview.py)
- [required] passivity | Preserve state | Snapshot Git, project files, handoff and experience state and instrument effect calls across both public previews | No mutations, run creation, adoption, checks, agent launches or authorization changes | pass | A real MCP client preserved project, handoff and experience snapshots. Both live previews left the Git index digest unchanged. | [workflow preview tests](../../../../tests/workflows/test_workflow_preview.py)
- [required] freshness | Avoid stale preview decisions | Change selection or candidate after preview and compare ordinary execution decisions | Execution re-evaluates inputs and ignores stale predictions | pass | Changing a plan or staged input after preview changed actual execution routing. A mid-preview index change was refused. | [commit preview tests](../../../../tests/workflows/test_commit_preview.py)

## Testing Strategy

Use the shared scenario harness and passive fixture snapshots. Include missing evidence, stale receipts and runtime-only decisions. Assert parity of compact text with structured responses. Use Arrange, Act, Assert for unit, integration and negative cases. Target at least 95% changed-code coverage. Run the Cortex quality gate, retain evidence for each required check and avoid blanket skips. Work sequentially in the existing checkout. Use isolated fixtures without additional checkouts or Git worktrees.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Preview diverges from execution | Use the same pure selectors and keep parity scenarios. |
| A read helper creates state | Guard write boundaries and verify absent directories stay absent. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
