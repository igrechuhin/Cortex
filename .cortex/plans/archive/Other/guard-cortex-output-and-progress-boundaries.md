---
title: "Guard Cortex output and progress boundaries"
component: "mcp-output"
work_type: infrastructure
status: DONE
priority: Medium
created: 2026-12-28
depends_on: ["enforce-test-process-deadlines-during-streaming-output"]
execution: agent
acceptance: 1
acceptance_baseline: 96157ad5f906aae0861e2071206d4995b8a3345f4c14821c8ba2f239acb67e57
---

## Goal

Protect MCP protocol output and keep workflow results independent of optional progress delivery across supported interfaces.

## Context

The user selected DFL 0.8.0 output isolation and its automated boundary checks. Cortex already defines typed progress in `src/cortex/core/progress_types.py` and safe delivery helpers in `context_logging.py`. Test those boundaries and close verified gaps without building another interface.

## Scope

**in_scope**

- MCP stdio traffic, structured progress, CLI rendering, diagnostics and handling of unavailable clients for existing workflow and quality events.
- Structural guard tests for direct writes plus behavioral tests through a real stdio transport.

**out_of_scope**

- No dashboard, new transport, new MCP tool, changes to outcome semantics or broad presentation rewrite. Preserve legitimate CLI and startup-hook output.
- No Git worktrees, clones or additional repository checkouts for coding, tests or experiments. Work sequentially in the existing checkout.

## Approach

Use the existing typed progress models as the shared representation. Keep diagnostics on their proper channel. Restrict protocol writes to the transport implementation and rendering to interface adapters. Test the observable protocol as well as the architectural boundaries.

## Implementation Steps

1. Map emitters in the session, execution and experience modules to MCP, CLI, hook and diagnostic consumers. Document which modules own each output channel.
2. Route verified bypasses through typed helpers. Isolate failures in optional reporting while preserving cancellation, task errors and durable decision evidence.
3. Add a source-aware guard against direct stdout writes and forbidden rendering dependencies in the core. Limit exceptions to documented adapter boundaries.
4. Run an initialized stdio client through progress, child output, diagnostics and disconnection cases. Compare structured fields with the corresponding CLI representation.

## Verification Checklist

- [ ] Step 1. Trace the call sites of `report_structured_progress` and `report_progress_safe` and identify the permitted CLI and hook entry points.
- [ ] Step 2. Review exception handling, event ordering and redaction. Compare successful and failed runs with and without a reporter.
- [ ] Step 3. Introduce fixture violations and legitimate examples including comments and CLI output. Verify only the violations fail.
- [ ] Step 4. Parse every protocol frame and compare final results, call counts and stored decisions across all delivery modes.

## Dependencies

Follows `enforce-test-process-deadlines-during-streaming-output` in the agreed implementation sequence. Reuse current progress models, process fixtures and the existing MCP client test harness.

## Success Criteria

- [required] stdout | Reserve MCP stdout for protocol frames | Exercise startup, normal progress, noisy child output, warnings and errors with a real stdio client | Every stdout frame parses as valid MCP traffic and diagnostics never corrupt the stream | pass | Captured every stdout line from startup through shutdown and validated JSON-RPC frames. Noisy child output, warning and error diagnostics, and private reporter values stayed off the wire. | [stdout (Cortex 494eb103a94a)](../../../../tests/integration/test_output_stdio.py)
- [required] structured | Use one typed event representation | Replay the same workflow and quality events through MCP and CLI adapters | Shared phase, order, outcome and counts agree without parsing presentation text | pass | Public handoff and gate progress matched the CLI JSON events and SDK callbacks in order, phase, outcome and counts. Passing and failing child runs reported one completed check each, with zero and one errors respectively. | [structured (Cortex 494eb103a94a)](../../../../tests/integration/test_output_stdio.py)
- [required] delivery | Keep optional reporting independent of work | Inject slow, unavailable and failing reporters into passing and failing operations | Final results and persisted decisions match controls and no work repeats | pass | Controls plus absent, stalled, failing and disconnected reporters preserved success and failure, with one stored decision per handoff and one gate invocation. Reconnecting after a broken notification recovered both workflow decisions. | [delivery (Cortex 494eb103a94a)](../../../../tests/unit/test_progress_delivery.py)
- [required] cancellation | Preserve real errors and cancellation | Cancel an operation while progress reporting fails and compare with a failing task | Cancellation remains observable and original failures cannot become successes | pass | Cancellation returned the public CancelledError response and left one failed publication. A failed diagnostic reporter preserved the original task exception and did not trigger a retry. | [cancellation (Cortex 494eb103a94a)](../../../../tests/unit/test_progress_delivery.py)
- [required] guard | Enforce ownership in automated checks | Introduce direct writes and renderer imports in core fixtures alongside legitimate CLI and hook examples | Invalid fixtures fail with a source location and documented adapters pass | pass | Package-wide AST scan passed. Eleven invalid source fixtures were rejected with file and line. CLI and startup-hook examples passed only in their owning functions. | [guard (Cortex 494eb103a94a)](../../../../tests/unit/test_output_guard.py)

## Testing Strategy

Use fixture modules for boundary checks and the existing stdio client for end-to-end cases. Include missing contexts, disconnected clients and sensitive-value sentinels. Use Arrange, Act, Assert for unit, integration and negative cases. Require at least 95% coverage of changed code through the Cortex quality gate. Record observed results against each criterion. Keep existing project checks and avoid blanket skips. Use standalone `# AI:` comments above non-obvious implementation decisions.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Text searches can misclassify comments | Inspect syntax and confirm behavior through the real transport. |
| Overbroad exception handling can mask work failures | Separate delivery exceptions from operation and cancellation paths. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
