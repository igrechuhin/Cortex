---
title: "Show read-only pipeline run timelines"
component: "pipeline-history"
work_type: feature
status: DONE
priority: Medium
created: 2026-12-25
depends_on: ["preview-do-and-commit-decisions"]
execution: agent
acceptance: 1
acceptance_baseline: 3634862a9bf8db57a03e23a710fcd294f8e1005ec854518a602344a97b858667
---

## Goal

Display a bounded, redacted, read-only timeline of the selected pipeline run, including completed runs after cleanup.

## Context

The DFL comparison highlighted the ability to inspect prior work without replaying it. Cortex already reports current status and append-only events through `src/cortex/tools/session/pipeline_handoff_io.py`. This plan owns the historical view of observed actions and their reasons. Prospective decisions and environment checks remain separate.

## Scope

**in_scope**

- Inspect the current run or a specified retained run through the existing MCP surface, using recorded logical steps, attempts and evidence.
- Show timestamps, measured durations, active work, outcome, retry or reuse reasons, invalidation and the first unresolved blocker in structured and compact text formats.

**out_of_scope**

- Launching, resuming, claiming, clearing, extending or marking a run abandoned during inspection.
- Storing unrestricted transcripts or commands, creating a second event log, or building a dashboard service.

## Approach

Read project-scoped events passively from the existing experience store and correlate live details only when identity matches. Use recorded boundaries for chronology and the preview reason format for explanations. Return explicit gaps where details are missing. Bound rows and bytes with stable continuation and allowlist displayed fields. Use preceding `# AI:` comments for non-obvious ordering rules.

## Implementation Steps

1. Define a read-only run query and stable ordering for repeated phases and interrupted attempts. Isolate project, pipeline and run boundaries including repeated runs in one session.
2. Project recorded attempts, timings, reasons and current blocker into typed rows. Distinguish elapsed time, completed duration and unknown measurements. Redact sensitive values before display.
3. Expose the query through the existing status or history interface with a compact rendering and bounded pagination. Document live, completed and unavailable examples.

## Verification Checklist

- [ ] Step 1 — Search `src/cortex/experience` for run windows, run-end markers and store initialization. Re-read query tests for sibling and cleared runs.
- [ ] Step 2 — Trace timestamps and reason fields from the recorded events. Compare `pipeline_handoff_io.py` and `experience/frontier.py` with retry, gap and redaction fixtures.
- [ ] Step 3 — Inspect `pipeline_handoff.py` dispatch and usage examples. Re-read pagination, read-only and missing-store tests with explicit run selection.

## Dependencies

Requires `preview-do-and-commit-decisions`. The preview supplies the shared explanation format. The earlier recovery work supplies durable step IDs, attempt ordinals and decision evidence.

## Success Criteria

- [required] history | Reconstruct a retained run | Inspect live, interrupted and completed fixtures including a cleared handoff and repeated phases | Both formats preserve recorded attempt order, reasons, statuses and blocker without conflating runs | pass | Live, interrupted and cleared attempts retain first observation order, unresolved failures, decisions and retry history in both views. | [history checks](../../../../tests/workflows/test_pipeline_timeline.py)
- [required] timing | Report only supported durations | Supply known start and end times, incomplete intervals and missing events | Completed intervals match the timestamps and gaps or active durations are labeled explicitly | pass | Clock-controlled fixture distinguishes measured 3 s from 5 s elapsed and unknown boundaries. | [timing checks](../../../../tests/workflows/test_pipeline_timeline.py)
- [required] bounded-output | Limit and sanitize history | Read a long fixture with sensitive sentinels through every page | Documented limits hold, pagination omits or repeats no retained row and no sentinel appears | pass | All 30 attempts paged exactly once under the 24-row and 64 KiB caps. Summary and tool detail fixtures hide sensitive sentinels. | [bounded-output checks](../../../../tests/workflows/test_pipeline_timeline.py)
- [required] passive-history | Keep inspection passive | Read absent, expired, sibling and completed run fixtures while monitoring state and execution calls | No state mutation, owner adoption, recovery, execution or cross-project disclosure | pass | Missing, foreign, expired and archived cases preserve files, SQLite evidence and ownership. A fresh MCP stdio snapshot confirmed no changes. | [passive-history checks](../../../../tests/experience/test_timeline_store.py)
- [required] incremental-read | Bound each incremental read by a per-run cursor | Instrument bytes read as a long stream grows and append partial UTF-8 characters and JSONL records across calls | Each call reads a bounded suffix without rescanning prior history, defers incomplete tails and delivers each completed event once in order | pass | Measured 32 KiB maximum suffix plus two 128-byte anchors. Split UTF-8 and JSONL tails delivered one event after completion. | [incremental-read checks](../../../../tests/workflows/test_timeline_stream.py)
- [required] cursor-integrity | Detect discontinuity and reject stale or foreign cursors | Rotate and truncate the event stream and reuse a cursor from another run or generation | Every discontinuity is explicit with a safe recovery path and no duplicate events, silent gaps or cross-run disclosure | pass | Rotation, truncation, rewrite, foreign run, stale projection and view mismatch returned explicit discontinuities with recovery instructions. | [cursor-integrity checks](../../../../tests/workflows/test_timeline_stream.py)
- [required] tool-details | Show compact activity with details only on request | Inspect summary and detail views with missing logs and sensitive sentinels | Summaries stay compact, details are fetched on demand, both expose only allowlisted redacted evidence and unavailable logs are identified explicitly | pass | Summary exposes counts only. Tool names and transport outcomes are allowlisted, with missing and incomplete activity labeled. | [tool-details checks](../../../../tests/workflows/test_pipeline_timeline.py)
- [required] tool-correlation | Pair tool starts and finishes by run, logical step, attempt and call IDs | Interleave operations, reverse completion order and reuse call IDs across attempts and runs | Each finish matches exactly its own start and incomplete activity stays explicit without guessed pairings | pass | Reverse finishes, repeated call IDs across attempts and runs, duplicate finishes and an open call matched only their exact composite identity. | [tool-correlation checks](../../../../tests/workflows/test_pipeline_timeline.py)
- [required] archived-inspection | Preserve observed decisions independently of current files | Inspect a retained completed run after handoff cleanup with sources, workflow, plan, Synapse and configuration changed or missing | The recorded decisions remain inspectable as originally observed with no recomputation, execution, adoption or mutation | pass | A cleared execution stayed identical after a successor started with workflow capture, validation and live projections disabled. | [archived-inspection checks](../../../../tests/workflows/test_pipeline_timeline.py)

## Testing Strategy

Use deterministic timestamps, terminal markers and an injected clock. Exercise data gaps, stale projections, paging limits and redaction through the public query. Use Arrange, Act, Assert for unit, integration and negative cases. Target at least 95% changed-code coverage. Run the Cortex quality gate, retain evidence for each required check and avoid blanket skips. Work sequentially in the existing checkout. Use isolated fixtures without additional checkouts or Git worktrees.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Cleanup removes the live projection | Use retained run evidence and identify gaps explicitly. |
| Shared session merges runs | Require the run boundary and avoid unscoped fallbacks. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._

### 2026-12-25T11:04:39Z — agent

## Acceptance criteria added

- [required] incremental-read | Bound each incremental read by a per-run cursor | Instrument bytes read as a long stream grows and append partial UTF-8 characters and JSONL records across calls | Each call reads a bounded suffix without rescanning prior history, defers incomplete tails and delivers each completed event once in order
- [required] cursor-integrity | Detect discontinuity and reject stale or foreign cursors | Rotate and truncate the event stream and reuse a cursor from another run or generation | Every discontinuity is explicit with a safe recovery path and no duplicate events, silent gaps or cross-run disclosure
- [required] tool-details | Show compact activity with details only on request | Inspect summary and detail views with missing logs and sensitive sentinels | Summaries stay compact, details are fetched on demand, both expose only allowlisted redacted evidence and unavailable logs are identified explicitly
- [required] tool-correlation | Pair tool starts and finishes by run, logical step, attempt and call IDs | Interleave operations, reverse completion order and reuse call IDs across attempts and runs | Each finish matches exactly its own start and incomplete activity stays explicit without guessed pairings
- [required] archived-inspection | Preserve observed decisions independently of current files | Inspect a retained completed run after handoff cleanup with sources, workflow, plan, Synapse and configuration changed or missing | The recorded decisions remain inspectable as originally observed with no recomputation, execution, adoption or mutation

## Reason

Add the requested DFL 0.6 incremental history reads, correlated tool activity and passive inspection of archived runs after source or configuration changes.
