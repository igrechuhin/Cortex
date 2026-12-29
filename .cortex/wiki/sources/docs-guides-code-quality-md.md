# Code quality guide

Standards and tooling for code quality in Cortex (file size, formatting, linting, types).

## File size limits

- **Hard limit**: 400 logical lines per file (blank lines, comments, and docstrings excluded).
- **Warning**: Files between 350 and 400 lines trigger a **warning** in the file size check; the check still passes.
- **Error**: Files over 400 lines fail the quality gate and block commit/CI.

The quality gate runs the file size check via `run_quality_gate()` (Phase A includes quality) or the script:

```bash
uv run python .cortex/synapse/scripts/python/check_file_sizes.py
```

Environment variables (optional):

- `MAX_FILE_LINES`: hard limit (default 400)
- `FILE_SIZE_WARN_LINES`: warn above this (default 350)
- `SRC_DIR`: source directory (default auto-detected)

## IDE integration

- **VS Code-based editors**: Use the project’s quality checks before commit; no extra settings required. For inline feedback, consider a line-count or “files over N lines” extension if desired.
- **Pre-commit**: File size is enforced as part of the Cortex quality gate (Step 12.6 in the commit pipeline). The check runs before the quality gate; warnings appear for files between 350–400 lines, and the run fails if any file exceeds 400 lines.

## Function length limits

- **Hard limit**: 30 logical lines per function (blank lines, comments, and docstrings excluded).
- **Violation**: Functions over 30 lines fail the quality gate and block commit/CI.

When either the file size or function length limit is exceeded, use the **helper module extraction pattern** (see below).

## Helper module extraction

When the quality gate reports file size (>400 lines) or function length (>30 lines) violations, resolve them using the **helper module extraction pattern**:

1. **Identify cohesive function groups** in the oversized file (e.g. validation helpers, formatting helpers).
2. **Extract** those groups into a new module named `*_helpers.py` (e.g. `phase4_metadata_helpers.py`).
3. **Update** the original module: import from the helpers module and keep the public API unchanged.
4. **Update tests**: add or adjust tests for the new helpers; keep coverage and update imports.
5. **Run the quality gate** to confirm file size and function length are within limits.

Naming: use `*_helpers.py` for extracted modules. Full pattern and examples are in the maintainability rules (e.g. `maintainability.mdc` via the rules directory or the `cortex://rules` resource). The do prompt also documents this pattern as the standard refactoring approach for quality violations.

## Test deadlines and workspace retries

For full and selected Python runs, `test_timeout` starts before pytest discovery.
The parallelism probe and test count keep their 30-second and 60-second caps
within that budget. Each read and the final wait use the time left on the same
monotonic clock. Silence, a partial line, continued output and a descendant that
keeps stdout open cannot extend the deadline. A timeout fails the gate and
retains up to the last 8 KiB of test output.

Progress callbacks run separately from pipe reads. Cortex combines pending
updates and sends a heartbeat every 20 seconds while waiting. Shutdown stops
new updates and waits up to 100 ms for an active callback. A callback already
running can finish later.

After a timeout Cortex allows one additional second for Python cleanup,
including progress shutdown. It asks the launched process to terminate, waits
up to 200 ms, then kills and reaps that same child if necessary. It never
signals the workspace group. Regression tests allow another 500 ms for
scheduler delays. The MCP polling interval is independent of these limits.

On macOS, Cortex checks the launcher's creation identity and verifies that no
descendants survived. After verified teardown the failed attempt can release
the workspace once the worker group exits. If proof is missing, including on
hosts without lineage support, `execution_uncertain` keeps the lease occupied.
An older success receipt cannot clear it, even for a reused process ID. A
`workspace_occupied` response calls for retry after completion or owner review
of an interrupted run. Keep the lease and receipts intact.

SwiftPM retains its own interrupt and runner cancellation sequence. See
[owned runs and workspace occupancy](../api/tools.md#owned-runs-and-workspace-occupancy)
for the retry contract.

## Related

- [Testing guide](testing.md) – coverage and tests
- [Commit pipeline](../design/commit-pipeline-phases.md) – Phase A and Step 12.6
