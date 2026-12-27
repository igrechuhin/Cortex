---
title: "Verify the running Cortex MCP build and workflow capabilities"
component: "session"
work_type: feature
status: DONE
priority: Critical
created: 2026-12-27
depends_on: []
execution: agent
acceptance: 1
acceptance_baseline: 0c2ec7705313089f5be2ad903ecc89c55b54988d3799572a259508cce54e6525
---

## Verify the running Cortex MCP build and workflow capabilities

## Goal

Let a client check the identity and required capabilities of the Cortex server it is using before it starts a workflow.

## Context

The connected server reported healthy transport but rejected `diagnose` and `contract`. A fresh server from revision `75bfeb3b` accepted both. The two project servers examined used `229953cc`. Both revisions declared version 1.2.0 and listed 14 tools. Treat these observations as regression examples. Determine current values at runtime.

This first plan owns runtime compatibility. The next two plans measure test selection and study recovery. Neither experiment is required for the compatibility check.

## Scope

**in_scope**

- Extend the existing connection health resource and readiness checks with build identity, a capability fingerprint and client comparison.
- Check required operations and phase contracts before the first dependent workflow action. Report the specific mismatch and a recovery instruction.

**out_of_scope**

- No new MCP tools, server restarts on behalf of users, package updates, network lookups or changes to quality policy.
- No test selection or recovery redesign. Use only the existing main checkout, including for tests. Do not create worktrees or other checkouts.

## Approach

Use the loaded distribution's build metadata or a stable digest of its actual code. Identify the expected revision or digest separately from a trusted client requirement or local Cortex source. A downstream application revision cannot identify the server. Derive the capability fingerprint from a versioned, sorted representation of registered tools, supported operations and phase contracts. Keep build identity separate so a compatible build can satisfy a client with no revision pin.

## Implementation Steps

1. Reproduce the two capability sets with inert fixtures. Inspect `src/cortex/tools/session/connection_health.py`, `connection_models.py`, `readiness_identity.py` and `readiness_capabilities.py`. Identify the client entry point that reads health before requesting workflow operations.
2. Extend the existing typed response with optional build and capability evidence. Reuse the operation enum, registry and `phase_contracts.py`. Capture loaded code identity once per process. Missing provenance must remain unknown. Exclude environment values, local paths and secrets.
3. Compare expected and observed evidence on the client path before any dependent write. Distinguish match, mismatch and unknown. A missing required capability or unverifiable required pin stops the dependent action. Support an old health response and an unknown operation reply without relying on either new operation for the first check. Keep transport health independent.
4. Document the compatibility check in `docs/api/tools.md` and the workflow guide. Show how to identify the server to refresh manually. Explain non-obvious choices in standalone `# AI:` comments above the relevant code.
5. Exercise the public resource and client through a fresh local MCP process and simulated older replies. Record the observed inputs, comparisons and test evidence for each criterion through Cortex.

## Verification Checklist

- [ ] Step 1. Compare both fixtures with the current operation enum and confirm that version and tool count alone cannot distinguish them.
- [ ] Step 2. Re-read the health model and capability code. Check canonical ordering, changing contract fields, missing build metadata and response size.
- [ ] Step 3. Trace the initial client action through matching, incompatible and legacy responses. Verify that blocked requests cause no workflow writes.
- [ ] Step 4. Compare both guides with actual fields and recovery instructions. Search for version-only compatibility claims.
- [ ] Step 5. Check the public MCP responses and the Cortex quality report against the criteria.

## Dependencies

This is the first plan. It has no prerequisite plan. Use the existing connection resource, diagnostic and workflow contracts.

## Success Criteria

- [required] loaded-build | Identify the executing server independently of the workspace | Compare two build fixtures with identical package versions and tool counts, then vary the project root | The two builds are distinguishable and changing the project root cannot change loaded build identity | pass | Source fixtures with the same version and tool inventory differed after a Python module change. Switching project roots did not change identity. Installed revision was absent when provenance did not match. | [test_runtime_capabilities.py](../../../../tests/workflows/test_runtime_capabilities.py)
- [required] capabilities | Detect operation and contract drift deterministically | Reorder identical input, remove a required operation and change a required contract field independently | Reordering preserves the fingerprint and each semantic change alters it | pass | Reordering tools, operations and required fields preserved the digest. Removing an operation or changing a field type changed it, and inconsistent evidence was rejected. | [test_runtime_capabilities.py](../../../../tests/workflows/test_runtime_capabilities.py)
- [required] compatibility | Check client requirements before execution | Exercise matching, missing capability, explicit revision mismatch and unavailable required pin cases through the client | The match proceeds and each unmet requirement stops the dependent write with a specific remedy | pass | The local client initialized one compatible session and refused missing operations, changed contracts, mismatched revision and unknown required build before any call. | [test_workflow_client.py](../../../../tests/workflows/test_workflow_client.py)
- [required] legacy | Handle a server that lacks the new checks | Feed an older health response and an unknown operation reply to the client | Transport health remains accurate, unavailable evidence stays unknown and unsupported actions do not run | pass | Legacy health stayed healthy with unknown capabilities. The checked client blocked legacy, unknown operation, malformed and oversized replies without making a write. | [test_workflow_client.py](../../../../tests/workflows/test_workflow_client.py)
- [required] passive | Keep the probe bounded and read-only | Inspect public health and diagnostic replies with private sentinels and instrument filesystem, process and network effects | No sensitive data, unsolicited update, write, process launch, network lookup or extra MCP tool | pass | The passive resource test observed no writes, process launch, network or usage initialization. Private sentinels were absent. The fresh server exposed 14 tools, health 3777 bytes and diagnose 8233 bytes. | [test_runtime_capabilities.py](../../../../tests/workflows/test_runtime_capabilities.py)
- [required] public-check | Verify the documented path | Compare a fresh local stdio response and controlled legacy replies with the guides and Cortex test report | Examples agree with observed fields, all relevant tests pass and changed code has at least 95% coverage | pass | Fresh local stdio returned matching health and diagnose fingerprints and allowed checked initialization. Cortex gate 494eb103a94a passed with 183 of 183 changed source statements covered and 91.76% overall. | [test_workflow_client.py](../../../../tests/workflows/test_workflow_client.py)

## Testing Strategy

Use Arrange, Act, Assert for unit tests of identity, normalization and comparisons. Extend `tests/workflows/test_readiness_identity.py` and `test_environment_readiness.py`. Use `tests/helpers/runtime_protocol.py` with a disposable empty fixture directory for integration. Include malformed replies and missing pins. Target at least 95% coverage of changed code through Cortex quality checks. Do not use blanket skips.

## Risks and Mitigation

| Risk | Mitigation |
|---|---|
| A previous process reads newly edited files | Capture loaded identity at startup and compare it with separate client evidence. |
| Missing features prevent diagnosis | Start with the existing health resource and handle absent fields in the client. |
| A capability change interrupts unrelated work | Evaluate only the requirements of the requested workflow and any explicit pin. |
| Runtime metadata exposes local information | Return bounded identifiers and test with private sentinels. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
