---
title: "Diagnose Cortex environment readiness"
component: "environment-readiness"
work_type: feature
status: DONE
priority: Medium
created: 2026-12-25
depends_on: ["show-read-only-pipeline-run-timelines"]
execution: agent
acceptance: 1
acceptance_baseline: 8d6ab5e9465cce0966ecc70b763912a19cc674d769e5c33f1ffea5105a108ef4
---

## Goal

Expose a passive environment readiness report that identifies actionable workflow prerequisites before execution.

## Context

Connection health can be green while a workflow needs unavailable tools, a different Synapse revision or missing executables. The requested diagnostic should explain those mismatches using local evidence. This final plan owns setup diagnostics and preserves existing transport health semantics.

## Scope

**in_scope**

- Show the running Cortex implementation identity and expected project version when known, local Synapse revision and compatibility, and required tool and phase availability.
- Report active quality adapter, executable discovery, effective test timeout and configuration source, with actionable and redacted explanations.

**out_of_scope**

- Installing, updating or repairing dependencies, pulling Synapse, probing credentials, making network requests or invoking checks and external executables.
- Starting sessions, changing settings, creating additional MCP tools or treating availability as a passing gate.

## Approach

Extend an existing read-only surface with a bounded structured report and compact text. Reuse the timeline’s redacted evidence and reason presentation. Distinguish the running Cortex build from the transport library version. Resolve expected capabilities from actual workflow contracts and inspect local metadata passively. Reserve blocking findings for confirmed missing requirements. Explain non-obvious precedence with preceding `# AI:` comments.

## Implementation Steps

1. Define typed findings with component, observed and expected values, evidence source, severity and remediation. Keep connection health independently readable and represent unavailable evidence explicitly.
2. Inspect loaded Cortex and local Synapse identities, actual exposed operations and phase contracts, configured adapter and executable permissions. Share gate configuration precedence with the runtime and report the effective timeout source.
3. Wire the report through the existing health or diagnostic interface. Document compact and structured results, limitations and operator actions for missing or conflicting prerequisites.

## Verification Checklist

- [ ] Step 1 — Search `src/cortex/tools/session/connection_health.py` and `core/mcp_stability_retry.py` for existing fields. Re-read compatibility and missing-data fixtures.
- [ ] Step 2 — Compare `tools/session/pipeline_handoff_validation.py`, live capability registration, `core/quality_gate_config.py` and adapter resolution against the diagnostic read paths. Re-read precedence tests.
- [ ] Step 3 — Review `docs/api/tools.md` and the existing MCP handler. Recheck response bounds, redaction, unchanged tool inventory and blocked side-effect assertions.

## Dependencies

Requires `show-read-only-pipeline-run-timelines`. Reuse the timeline’s bounded, redacted findings presentation and the earlier workflow identity and contract metadata.

## Success Criteria

- [required] compatibility | Report implementation and workflow compatibility | Supply aligned, mismatched and unknown Cortex and Synapse identities plus missing required phases and operations | Confirmed deviations identify the affected component and remedy, and absent evidence remains unknown | pass | Matched and mismatched Cortex and Synapse identities are distinguished from missing evidence. Missing registry tools, handoff and plan operations, and phase definitions identify the required remedy. | [identity comparison checks](../../../../tests/workflows/test_readiness_identity.py)
- [required] settings | Explain effective quality readiness | Compare adapter, executable and timeout findings with runtime resolution under default, project, session override and invalid settings | Resolved values and sources match, and invalid settings or unavailable required tools produce actionable findings | pass | Compared runtime and diagnostic results for the global default, project policy, Commit task, newer Fix task, invalid settings, detected adapters, missing tools and executable permissions. | [runtime parity checks](../../../../tests/workflows/test_readiness_quality.py)
- [required] passive-diagnostics | Avoid effects and leakage | Inspect through the public surface with sentinels and instrumented file, process, network and workflow boundaries | Both outputs stay bounded and redacted with no writes, external launches or network calls | pass | Public checks found no file changes, process launches, network calls, workflow dispatch or sentinel leaks. A fresh server returned 17 findings with compact text in less than 7 KiB. Non-object project metadata retained the JavaScript fallback. | [passive boundary checks](../../../../tests/workflows/test_environment_readiness.py)
- [required] compatibility-surface | Preserve existing clients | Compare the health response and published tool inventory before and after adding diagnostics | Existing health fields remain compatible and no top-level tool is added | pass | A real stdio server preserved all health response fields and the same 14 tools before and after a diagnostic call. | [health and inventory checks](../../../../tests/workflows/test_environment_readiness.py)

## Testing Strategy

Cover local metadata and permission fixtures, missing optional adapters, inactive integrations, configuration precedence and public response parity. Simulate version drift without changing the installed environment. Use Arrange, Act, Assert for unit, integration and negative cases. Target at least 95% changed-code coverage. Run the Cortex quality gate, retain evidence for each required check and avoid blanket skips. Work sequentially in the existing checkout. Use isolated fixtures without additional checkouts or Git worktrees.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| A transport version appears to be Cortex | Label each identity by its actual source and report unavailable comparisons. |
| The probe triggers setup or exposes secrets | Use passive metadata readers and an allowlist of safe fields. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._

## Partial Progress Log

- 2026-12-25: Added passive readiness reporting for Cortex and Synapse versions, live tool and phase availability, active adapter, executable permissions and timeout sources. Fresh stdio confirmed unchanged files and 14 tools. Two empty-workspace tests timed out during ancestor scans. Fix the scans, verify the full suite and review all four criteria. — files: docs/api/tools.md, src/cortex/services/framework_adapters/php_adapter.py, src/cortex/services/framework_adapters/python_adapter.py, src/cortex/tools/execution/pre_commit_config.py, src/cortex/tools/execution/pre_commit_zero_arg_tools.py, src/cortex/tools/session/pipeline_handoff.py, src/cortex/tools/session/workflow_preview.py, src/cortex/tools/session/readiness.py, src/cortex/tools/session/readiness_identity.py, src/cortex/tools/session/readiness_capabilities.py, src/cortex/tools/session/readiness_quality.py, src/cortex/tools/session/environment_readiness.py, tests/unit/test_filtered_test_adapters.py, tests/unit/test_python_adapter.py, tests/workflows/test_readiness_identity.py, tests/workflows/test_readiness_quality.py, tests/workflows/test_environment_readiness.py

- 2026-12-25: Fix eliminated unnecessary recursive scans of marker-free directories. A fresh full run passed 9,607 tests with four skips, 91.74% overall coverage and 501 of 502 measured changed statements covered. Review all four criteria and finalize after the implementation retry limit. — files: src/cortex/services/language_detector.py, tests/workflows/test_readiness_quality.py
