# Changelog

This file records release changes for Cortex. Versions follow semantic versioning.

## 1.2.0 — Unreleased

This release is prepared for review. Required verification and publication remain
pending; no release date or successful installation is claimed.

### Added

- Cortex Plan, Do, and Commit are available as project Codex skills. Named Git
  checkpoints preserve tracked changes before commit preparation, and the
  session tool can inspect and configure repository Git LFS.
- Plans can record required acceptance checks and their evidence before
  completion. Deferred and reference plans can be archived and restored.
- Quality gates support project test timeouts, focused test selections, and
  ordered commit and fix checks. Focused selections do not certify full-suite
  coverage.
- The optional staged SwiftPM commit path runs the full suite on the final
  staged tree after the required guards. Standard commit workflows can reuse
  verified SwiftPM results when the relevant inputs still match.
- Optional paired uv cache and tool directories for generated plugin packages,
  applied consistently to MCP and SessionStart commands. Existing default commands
  and GitHub or wheel sources remain supported.

### Fixed

- `cortex --help` prints usage and exits before starting a server or inspector.
- The bridge connects to the configured child port and forwards diagnostics
  without accumulating unread output in child pipes.
- The published setup inventory includes `setup_codegraph`.
- Pipeline claims preserve the ownership registry when it cannot be read or
  contains malformed entries.
- Swift Testing results are read from the runner summary line, so status words
  in test names no longer misclassify a successful run or block coverage.
- Quality runs distinguish an owner's existing request from another session's
  active run. A checkout lease prevents concurrent test processes across server
  processes and remains guarded while live test descendants exist.
- Quality gate workers reap exited child processes before checking for an
  occupied checkout, while live workers still prevent concurrent runs.
- The final commit gate uses the project test timeout, or the Cortex default
  when no timeout is configured.
- The Markdown gate can use the approved installed, pinned rumdl executable
  without the shared uv cache, verifying dependency provenance and preserving
  genuine lint failures.
- Real packaged and generated-plugin protocol fixtures use test-owned uv state.
  Bounded, redacted startup diagnostics keep child stderr separate from MCP stdout.
- Completed quality results can be recovered after a reconnect when ownership
  and the result still match.

### Changed

- Cortex now uses FastMCP 4 and MCP SDK 2. Cold package and generated-plugin
  installation tests run in the scheduled and manual CI suite.
- Persistent plan holds require operator approval. An agent can skip a plan
  for its current run while leaving the shared plan eligible for a later run.
- Removed the optional Project Access operations and their separate policy.
  Normal source work remains subject to the native host permissions.
- Package, runtime and editable lock metadata are aligned at 1.2.0, following the
  existing GitHub release series whose previous published release is 1.1.1.

### Release references

- [Previous published release: 1.1.1](https://github.com/igrechuhin/Cortex/releases/tag/1.1.1)
- [Release procedure](docs/development/releasing.md)
- [Plugin launch configuration](docs/guides/plugins.md)
