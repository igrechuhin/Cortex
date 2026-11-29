---
title: "Require operator approval for persistent plan blocks"
component: "plan-lifecycle"
work_type: fix
status: DONE
priority: High
created: 2026-11-29
depends_on: []
execution: agent
---

## Goal

Make a persistent manual plan block depend on verified operator approval and continue Cortex Do past temporary obstacles.

## Context

In the reported incident, an agent used a matching plan digest and a legacy BLOCKED roadmap row to disable dependency-ready work. Cortex MCP exposes agent identity and workspace data, with no authenticated operator approval channel. The existing branch already has a related completed transition guard.

## Scope

**in_scope**

- Effective plan eligibility, guarded registration, dependency resync, and Cortex Do candidate skipping.
- A local operator-controlled approval path, documentation, and regression evidence.

**out_of_scope**

- TradeWing changes or queue runs, changes to unrelated Cortex plans, commits, and publication.

## Approach

Use a host administrator-managed approval source outside the workspace and bind entries to an exact active plan path. Treat old status fields and roadmap rows as projections. Use the dependency graph in Do and keep temporary skip reasons inside the current invocation.

## Implementation Steps

1. Close agent-originated manual blocks and verify administrator approvals during graph reads and status writes.
2. Keep plan and live roadmap status aligned when registering or resyncing affected dependencies.
3. Integrate effective eligibility and run-local skips into the Cortex Do entry point and single pass.
4. Exercise the regressions and real MCP entry points, then run the Cortex gates and finalize.

## Verification Checklist

- Inspect plan graph, registration, completion, and the discovered Do prompt and package entry.
- Exercise a stale roadmap BLOCKED row, unapproved requests, approved holds, unmet dependencies, and skip followed by the next eligible item.
- Confirm the roadmap projection and plan status converge and unrelated work remains intact.

## Dependencies

Existing Cortex MCP runtime and local Synapse checkout.

## Success Criteria

- An agent cannot establish a durable manual block by supplying plan or roadmap data.
- Verified operator intent remains effective when declared dependencies finish.
- Temporary prerequisites are recorded within the current Do run and the next eligible item is attempted.

## Testing Strategy

Use arrange-act-assert regressions, MCP prompt and tool smoke checks, and the Cortex quality and docs gates. Target 95% coverage of changed decision paths.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Legacy BLOCKED rows hide eligible work | Select by computed graph status and reconcile relevant rows during normal writes. |
| Approval source can be forged by a workspace writer | Verify the host file and its directory ownership and modes. |
| Repeated skip stalls Do | Exclude the exact skipped slug for the current run and retain its reason. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
