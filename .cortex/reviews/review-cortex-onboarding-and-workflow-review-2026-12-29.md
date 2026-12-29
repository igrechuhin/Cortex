# Cortex repository review

Reviewed on 2026-12-29 at 11:41 local time.

## Result

Reviewed the public README, onboarding guides, developer commands, package
and container entry points, setup prompts, transport behavior, and prior
session ownership findings. The automated gate covers the regular Python
suite. Manual inspection focused on the user-facing paths and the previous
issue tracker. This review does not certify every historical design document
or a remote deployment.

## Verification

- A fresh stdio server returned 14 tools, six resources and a healthy
  connection. A generic client saw ten tools over the loopback bridge on a
  custom port. FastMCP 4.2.4 delegates trust to the local host on stdio
  and applies component filters on the bridge's HTTP backend.
- The documented walkthrough returned 13 observations, including plan
  selection, commit preview, and recovery. The demo uses temporary files
  and simulated agents and Git.
- The local executable returned help and exited. The lock check resolved
  96 packages. The Markdown scan checked 520 local references across
  95 root and documentation files. The scan covered local targets only.
- The regular Cortex test run passed 10,136 tests with four skips and
  92.21% line coverage. Type, lint, formatting and spelling checks passed.
  Markdown initially rejected five explicit HTML anchors. After replacing
  them with headings, a focused Cortex gate covering onboarding, the demo,
  command examples, links, and inventories passed with zero errors or warnings.
  The documentation gate passed timestamps, roadmap sync and progress consistency.
- The local build produced `cortex-1.2.0-py3-none-any.whl` with both declared
  console scripts, bundled workflow schemas and tokenizer assets.

## Scores

The October 9 report focused on pipeline identity. This review covers a
broader surface, so score changes reflect the scope as well as the fixes.

| Metric | Score | Prior | Delta | Evidence |
| --- | --- | --- | --- | --- |
| Architecture | 9 | 9 | 0 | Transport selection lives in `transport_config.py` and registration in `setup/lazy_prompt_registration.py`. The architecture guide traces the workflow and storage boundary. |
| Test Coverage | 8 | 9 | -1 | The October score covered a smaller implementation with full changed-file coverage. This assessment uses 92.21% overall line coverage and tests for the help command, invalid registry data and bridge startup. |
| Documentation | 9 | 7 | +2 | A runnable walkthrough, first-session example, architecture diagram and updated changelog accompany inventory and link checks. |
| Code Style | 9 | 8 | +1 | Formatting and lint checks passed. Ownership rationale now sits outside the docstrings. |
| Error Handling | 9 | 9 | 0 | Registry reads distinguish missing files from invalid JSON and I/O failures before any save. The public regression tests check byte preservation. |
| Performance | 8 | 8 | 0 | The bridge forwards diagnostics without buffering an unread pipe. Session resolution scans the experience store once per candidate search. |
| Security | 8 | 9 | -1 | This scope includes deployment and transport trust. The container excludes local project state. Client names provide filtering on HTTP but cannot establish identity. No external deployment was verified. |
| Maintainability | 8 | 8 | 0 | Prompt visibility and visible README counts are checked against the inventory. The historical API catalog still requires clear separation from current examples. |
| Rules Compliance | 9 | 9 | 0 | Source, tests, and documentation passed Cortex checks in the original checkout. |
| Overall | 8.6 | 8.4 | +0.2 | 77 points across nine metrics. |

No metric stayed unchanged across all three reports. The prior tracker had
three open findings and no resolved or declined issues to reclassify.

## Issue Tracker

| ID | First Found | Status | Location | Description |
| --- | --- | --- | --- | --- |
| REV-2026-10-09-1 | 2026-10-09 | WONTFIX | `src/cortex/tools/session/pipeline_handoff_session.py:98` | Low. Remote or inaccessible owners can retain old entries. Expiring them solely by age can let two live processes claim the same run. Keep the conservative check. |
| REV-2026-10-09-2 | 2026-10-09 | RESOLVED | `src/cortex/tools/session/pipeline_handoff_session.py:117` | Medium. A failed read could erase existing ownership. Registration and adoption now decline writes on invalid input. |
| REV-2026-10-09-3 | 2026-10-09 | RESOLVED | `src/cortex/tools/session/pipeline_handoff_lock.py:96` | Low. Moved the implementation rationale out of rendered API documentation in the lock and session modules. |
| REV-2026-12-29-1 | 2026-12-29 | RESOLVED | `README.md:10` | Medium. A stale release note and multiple installation paths obscured first use. Lead with one team example, the demo, and one setup path. |
| REV-2026-12-29-2 | 2026-12-29 | RESOLVED | `docs/getting-started.md:37` | Medium. The guide advertised retired tools and omitted setup hook effects. Use published resources and explain the configuration writes. |
| REV-2026-12-29-3 | 2026-12-29 | RESOLVED | `src/cortex/main.py:316` | High. The documented help command could wait for MCP input. Exit before starting any server mode. |
| REV-2026-12-29-4 | 2026-12-29 | RESOLVED | `src/cortex/discovery/published_inventory.py:34` | Medium. CodeGraph setup was absent from the published inventory. Compare conditional names to runtime visibility in tests. |
| REV-2026-12-29-5 | 2026-12-29 | RESOLVED | `src/cortex/bridge.py:57` | Medium. The bridge ignored a port-only override on the client side. Use the child port unless a URL is explicit. |
| REV-2026-12-29-6 | 2026-12-29 | RESOLVED | `src/cortex/bridge.py:100` | Medium. Unread child pipes could stall service. Discard HTTP stdout and inherit diagnostics. |
| REV-2026-12-29-7 | 2026-12-29 | RESOLVED | `docs/architecture.md:42` | Medium. Corrected transport defaults and documented differences in tool visibility across connections. |
| REV-2026-12-29-8 | 2026-12-29 | RESOLVED | `Dockerfile:5` | Medium. The old build copied the entire workspace and the example did not mount a project. Limit build inputs, use the installed entry point and document a writable project mount. |
| REV-2026-12-29-9 | 2026-12-29 | RESOLVED | `.pre-commit-config.yaml:21` | Low. Align local formatting and import sorting with the locked Black and Ruff versions and document the Make targets. |
| REV-2026-12-29-10 | 2026-12-29 | RESOLVED | `docs/guides/troubleshooting.md:100` | Low. Replace renderer-specific heading suffixes with stable targets and repair stale links. |

## Improvement suggestions

All actionable fixes in the tracker were applied. The remaining owner retention
trade-off is intentional.

## Session analysis

### Context effectiveness

The analysis resource returned tool data only. Session-level precision,
recall and context utilization were unavailable.

### Session optimization

The first pass missed command examples required by the developer guide tests.
Check visible README examples against the published inventory and command
tests before running the full suite. The new assertions cover visible counts,
setup visibility and the onboarding calls. No usage-pattern dataset was
available from the configured resource.

### Tools optimization

Cortex reported 14 tools and no consolidation candidates. It flagged the
length of the pipeline handoff documentation. The review retained the current
tool API and kept workflow details out of the README.

## Next

The local walkthrough is the verified presentation path. Docker was unavailable
on this machine. The Smithery launcher and a fresh install from the remote Git
branch were not tested. This review was filed under `.cortex/reviews/` and
referenced in the project wiki under `.cortex/wiki/analyses/`.
