---
title: "Document Cortex workflows with reproducible demos"
component: "workflow-documentation"
work_type: docs
status: DONE
priority: Medium
created: 2026-12-25
depends_on: ["diagnose-cortex-environment-readiness"]
execution: agent
acceptance: 1
acceptance_baseline: 79b11969378b61a944783b28863603678e5a9f1a22280c9d9868cefe716d0654
---

## Goal

Publish one English, README-linked guide with runnable, reproducible demonstrations of the shipped Cortex workflow commands.

## Context

The requested DFL 0.6 documentation improvement helps operators choose a command by task and verify what it did. This plan owns the guide, isolated examples and their verification. The preceding plans own the underlying workflow features and diagnostics.

## Scope

**in_scope**

- A concise task-to-command table and step-by-step walkthroughs with exact inputs, expected outputs, observable checks and clear simulation labels.
- Reusable deterministic fixtures covering Plan → Do → Commit, interruption recovery, test decisions, preview, timeline and readiness through shipped entry points.

**out_of_scope**

- New workflow commands, orchestration tools, product behavior, live model calls, network access or publishing.
- Real staging, commits, pushes, user-state changes, extra repository checkouts or Git worktrees.

## Approach

Link one canonical guide from `README.md` and reuse `docs/guides/workflows.md`, `docs/api/tools.md` and the existing workflow scenario harness. Let readers choose a case, provide the documented input, inspect the output and verify the next decision. Clearly distinguish simulated effects from actual public commands. Use a preceding `# AI:` comment for any non-obvious fixture constraint.

## Implementation Steps

1. Inventory the shipped command and MCP interfaces after the prerequisites land. Add a task-to-command table and direct README link, including access to preview, timeline and environment diagnostics.
2. Create a reusable isolated demo with deterministic responses. Walk through Plan → Do → Commit, interruption with inspect, resume and fresh rerun, then test selection, evidence reuse and full-suite fallback. Give each case exact inputs, expected outcomes and reader checks.
3. Exercise the walkthrough through the existing CI or Cortex verification path. Check links, available commands and meaningful output fields and trace counts. Prove repeatability and guard all external effects.

## Verification Checklist

- [ ] Step 1 — Search `README.md` and `docs/guides/workflows.md` for command references. Re-read the task table against actual shipped operations and the current API guide.
- [ ] Step 2 — Compare guide examples with the fixtures in `tests/workflows` and the recovery and test selection scenarios. Re-read simulated effect labels and branch-specific expectations.
- [ ] Step 3 — Re-read the walkthrough verification and its gate integration. Inspect two isolated runs and negative cases with a broken link, unavailable command or changed outcome.

## Dependencies

Requires `diagnose-cortex-environment-readiness`. Use the final shipped diagnostics alongside the earlier preview, timeline, scenario and recovery interfaces. No DFL installation is required.

## Success Criteria

- [required] discoverability | Make the guide accessible by task | Follow the README link and validate table targets and commands against shipped interfaces | Each task reaches an English walkthrough with supported commands, exact inputs, expected output and a check | pass | The README reaches the English guide. All thirteen table inputs and section links match the command checks and observed outcomes. | [Workflow guide](../../../../docs/guides/workflows.md#run-the-workflow-demos)
- [required] workflow-demo | Demonstrate ordinary work and observability | Execute the documented Plan, Do, Commit, preview, timeline and readiness examples in the isolated harness | Every example produces the stated decision and labels simulated actions explicitly | pass | Created Example, previewed both decisions, observed eight simulated Do calls and three Commit calls, inspected the interrupted timeline and read the Python adapter. | [Demo entry point](../../../../tests/workflows/walkthrough.py)
- [required] recovery-demo | Explain recovery choices after interruption | Exercise inspection, resume and fresh rerun from equivalent interrupted fixtures | Checks distinguish passive inspection, same-run continuation and independently authorized new run identity | pass | Inspection observed interruption, resume kept the original ID and two retries, and an independently simulated grant created a different run with zero phases. | [Recovery examples](../../../../tests/workflows/walkthrough_decisions.py)
- [required] test-decisions | Demonstrate selection, reuse and fallback | Execute the three test decision examples with fixed evidence | Checks identify chosen scope, reuse justification and the full-suite fallback reason | pass | Observed CoreTests, zero final executions with an unchanged full-suite receipt, and the project-configuration-or-root-input fallback for Package.swift. | [Swift decisions](../../../../tests/workflows/walkthrough_decisions.py)
- [required] isolation | Keep examples reproducible and harmless | Run the demo twice with deterministic inputs and effect guards | Equivalent results with zero live model or network calls, staging, commits, pushes, user-state changes or additional checkouts | pass | Two isolated executions returned equivalent observations under network, process and file guards. The runner used simulated agent replies, grants, Git and Swift output. | [Effect guard](../../../../tests/workflows/walkthrough.py)
- [required] verification | Detect documentation drift | Exercise the existing gate or CI check on valid and deliberately incorrect walkthrough fixtures | Valid examples pass and broken links, unsupported commands and semantic output mismatches each fail | pass | Verified the documented invocation twice. Negative fixtures rejected a missing guide, a broken target, an unsupported command and three incorrect results. | [Walkthrough regression checks](../../../../tests/workflows/test_walkthrough.py)

## Testing Strategy

Validate example parsing, links and expected outcomes in the documented verification path. Include a complete deterministic run and negative fixtures for stale commands and misleading simulated results. Use Arrange, Act, Assert for unit, integration and negative cases. Target at least 95% changed-code coverage. Run the Cortex quality gate, retain evidence for each required check and avoid blanket skips. Work sequentially in the existing checkout. Use isolated fixtures without additional checkouts or Git worktrees.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Guide examples drift from shipped decisions | Derive observable assertions from the existing scenario fixtures and check command availability. |
| A reader triggers a real side effect | Use guarded fixture entry points and visibly label simulated mutations. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
