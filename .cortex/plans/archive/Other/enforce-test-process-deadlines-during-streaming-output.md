---
title: "Enforce test process deadlines during streaming output"
component: "test-process-supervision"
work_type: fix
status: DONE
priority: High
created: 2026-12-28
depends_on: ["track-loaded-workflow-dependencies-across-resume"]
execution: agent
acceptance: 1
acceptance_baseline: cf7f39c5789201aa175efd16695e9bb88ab94ab0da7458b3a1c58e7157d7e78b
---

## Goal

Bound the time spent running tests and handling their output even when a process stops writing or a descendant holds the output pipe open.

## Context

The user selected consistent process supervision after the DFL comparison. In `src/cortex/services/framework_adapters/python_adapter.py`, `_complete_streaming_test_run` collects stdout before `wait(timeout=...)`. A stalled reader can delay that timeout. Ordered checks currently pass no progress callback. Preserve the existing SwiftPM cancellation and workspace ownership guarantees.

## Scope

**in_scope**

- Full, selected and streaming Python test execution, shared deadline semantics, bounded cancellation and worker completion evidence.
- Regression coverage of SwiftPM-specific interruption, descendant verification, ownership and retry behavior.

**out_of_scope**

- No test selection changes, blanket timeout increases, workspace lease bypass, process-name killing or unrelated subprocess migration.
- No Git worktrees, clones or additional repository checkouts for coding, tests or experiments. Work sequentially in the existing checkout.

## Approach

Track elapsed time from process launch with a monotonic deadline. Process output independently of supervision and use the remaining budget for every blocking operation. Define a separate bounded cleanup allowance. Keep adapter-specific cancellation where launchers control their own descendants. Preserve `execution_uncertain` whenever completion cannot be proved.

## Implementation Steps

1. Reproduce silence, partial lines and inherited pipes with controlled workers. Trace `_collect_streaming_output`, the selected path and the ordered caller.
2. Share deadline accounting across test execution paths. Bound reads, shutdown, output collection and heartbeat lifetime. Preserve parsing and normal progress.
3. Request cancellation only for jobs owned by the attempt. Reap workers within the cleanup bound and propagate uncertain outcomes into `pre_commit_workspace.py`. Preserve `swift_test_process.py` semantics.
4. Extend worker lifecycle tests and document timeout, cleanup and retry outcomes in the quality guide.

## Verification Checklist

- [ ] Step 1. Check that the baseline timeout scenario uses the streaming branch and a paired control exercises the ordinary branch.
- [ ] Step 2. Re-read the Python adapter and progress callback paths. Verify completion does not reset the budget and a slow callback cannot hide a timeout.
- [ ] Step 3. Review lease, attempt and receipt checks with a surviving descendant, missing evidence and a stale receipt from a previous attempt.
- [ ] Step 4. Compare actual elapsed time, process liveness and lease state in the public quality path with documented expectations.

## Dependencies

Follows `track-loaded-workflow-dependencies-across-resume` in the agreed implementation sequence. Reuse existing process identity fixtures and workspace lease checks.

## Success Criteria

- [required] deadline | Bound streaming execution independently of stdout | Exercise a silent worker, a partial line and a descendant retaining the pipe | Each returns a timeout within the configured deadline plus documented bounded cleanup and test tolerance | pass | Silent, partial-line, inherited-pipe and early-EOF workers timed out in 0.9–2.5 seconds with a 1-second deadline, 1-second cleanup and 0.5-second tolerance, with and without progress. | [deadline (Cortex 494eb103a94a)](../../../../tests/unit/test_python_adapter.py)
- [required] cancellation | Stop only owned processes | Run a worker that ignores initial cancellation alongside an unrelated sentinel | The sentinel survives and the worker is reaped or reported uncertain within the cleanup bound | pass | A launcher that ignored termination was reaped within 2.5 seconds. The unrelated sentinel stayed alive. Denied or incomplete cleanup could not verify completion. | [cancellation (Cortex 494eb103a94a)](../../../../tests/unit/test_python_adapter.py)
- [required] lease | Prevent overlapping work after an uncertain timeout | Leave a live descendant and replay an older success receipt | Another attempt stays blocked until exact completion evidence is available | pass | Full and selected workers timed out within 4.5 seconds on a 3-second budget. An escaped descendant survived and the worker withheld completion. A replayed success for a different attempt left the workspace occupied even after child exit. Verified teardown allowed the next launch. | [lease (Cortex 494eb103a94a)](../../../../tests/unit/test_quality_workspace_recovery.py)
- [required] streaming | Maintain useful progress and clean shutdown | Compare normal, verbose, quiet and cancelled jobs with progress enabled and disabled | Passing results agree, failures retain diagnostics and no heartbeat or reader leaks | pass | Twelve combinations of verbose, quiet and failed runs agreed on counts, coverage scope and diagnostics. Heartbeat shutdown and blocked callbacks passed the cancellation checks. No reader thread owns a pipe. | [streaming (Cortex 494eb103a94a)](../../../../tests/unit/test_python_adapter.py)
- [required] parity | Preserve adapter-specific guarantees | Run full and selected Python controls and existing SwiftPM timeout and escaped-child scenarios | Normal results stay consistent and uncertain SwiftPM termination cannot free a lease | pass | Full and selected Python checks passed. SwiftPM verified same-group and separate-group cancellation allowed retry. Live, escaped and unverifiable SwiftPM descendants kept the lease occupied. Full gate changed coverage reached 205 of 206 executable lines. | [parity (Cortex 494eb103a94a)](../../../../tests/unit/test_quality_workspace_recovery.py)

## Testing Strategy

Use a controllable clock for boundary tests and real short-lived fixture processes for integration checks. Extend `tests/unit/test_python_adapter.py` and `tests/unit/test_quality_workspace_recovery.py`. Always clean up test-owned processes. Use Arrange, Act, Assert for unit, integration and negative cases. Require at least 95% coverage of changed code through the Cortex quality gate. Record observed results against each criterion. Keep existing project checks and avoid blanket skips. Use standalone `# AI:` comments above non-obvious implementation decisions.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Inherited pipes can outlive a launcher | Bound draining independently from process exit. |
| A reused process ID can misidentify a job | Require matching ownership and attempt evidence before cancellation or release. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
