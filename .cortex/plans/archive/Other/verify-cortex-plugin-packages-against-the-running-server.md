---
title: "Verify Cortex plugin packages against the running server"
component: "plugin-distribution"
work_type: infrastructure
status: DONE
priority: Critical
created: 2026-12-28
depends_on: ["protect-workflow-file-rollback-from-conflicting-edits"]
execution: agent
acceptance: 1
acceptance_baseline: e03c37a83445b7d9c8aef56cd871c70d87bc1059f8746fa70eb718321a4116a0
---

## Goal

Provide one repeatable check that proves the expected Cortex package is complete and the configured host launches the matching runtime.

## Context

The user requested the consistency checks suggested by DFL 0.9.1. The installed Codex wheel and the source at `58d9b4e3` both report 1.2.0. The inspected wheel lacked `workflow_preview.py`, `timeline_stream.py` and `runtime_capabilities.py`. A connected health response lacked runtime evidence. The completed runtime identity work supplies the probe. This plan checks distribution and launch end to end.

## Scope

**in_scope**

- The build inputs, assembled Codex and Claude packages, installed launch references and read-only verification of the responding server.
- A reusable verdict for the automatic updater and a deterministic repository check for shipped workflows.

**out_of_scope**

- No live installation, host trust changes, marketplace publication, automatic updates or additional MCP tools.
- No Git worktrees, clones or additional repository checkouts for coding, tests or experiments. Work sequentially in the existing checkout.

## Approach

Build expected evidence from trusted assembly inputs before inspecting output. Reuse `src/cortex/setup/plugin_package.py`, `runtime_build.py`, `runtime_capabilities.py` and `require_runtime`. Report separate results for packaging, the selected launch target, connection health and the required operations and contracts. A mismatch or unknown required value prevents promotion.

## Implementation Steps

1. Bind the source revision, package metadata, wheel contents, Synapse revision, referenced assets and generated manifests to a reproducible inventory. Validate all declared workflow entry points and their applicable scenarios.
2. Resolve the effective MCP and startup wheel references for each host. Verify bytes and build identity even when the target is outside the installed cache or uses escaped paths.
3. Launch each generated package with `tests/helpers/real_plugin_fixture.py` in disposable host configuration. Check live health, required handoff operations and phase contracts before any dependent write.
4. Expose the check to the normal Cortex verification path and future updater. Document failure handling and independent installed-package checks in `docs/guides/plugins.md`.

## Verification Checklist

- [ ] Step 1. Compare `WORKFLOWS`, the host manifests, bundled prompts, skill bodies, hooks and documentation assets against independent source expectations.
- [ ] Step 2. Re-read `_wheel_requirement`, `_hooks` and `_mcp_server`. Check alternate paths, stale wheels, missing files and deliberate same-version substitutions.
- [ ] Step 3. Compare the responding server with the expected build. Verify legacy, incomplete and incompatible responses produce actionable, bounded findings.
- [ ] Step 4. Run the documented checks against both package formats and confirm that injected faults fail the verification gate without changing real installations.

## Dependencies

Follows `protect-workflow-file-rollback-from-conflicting-edits` in the agreed implementation sequence. Build on the completed runtime identity and plugin packaging plans. The following Git updater consumes this verdict.

## Success Criteria

- [required] inventory | Verify shipped workflow coverage | Enumerate declared workflow entry points and their deterministic checks, then omit one asset or scenario | Every valid entry is covered and any omission produces a precise failure | pass | Removing each workflow check in turn identified the missing scenario. Asset omissions named the mismatched file. | [inventory (Cortex 494eb103a94a)](../../../../tests/tools/test_plugin_package.py)
- [required] bundle | Check both distributions against trusted inputs | Assemble Codex and Claude packages, then alter wheel metadata, a Synapse asset, generated skill, hook or manifest independently | Both intact packages pass and each mismatch identifies the affected component | pass | Both intact distributions passed. Independent changes to wheel, Synapse, generated skills, hooks, manifests or other bundled assets were rejected. | [bundle (Cortex 494eb103a94a)](../../../../tests/tools/test_plugin_package.py)
- [required] launch-target | Verify the wheel actually selected by both launchers | Substitute an external wheel under the same version and repeat with escaped paths | Startup and MCP resolve to verified bytes or promotion is refused | pass | Escaped external URIs and plugin-root references resolved to trusted bytes. Same-version substitutions and inconsistent references failed. | [launch-target (Cortex 494eb103a94a)](../../../../tests/tools/test_plugin_package.py)
- [required] live-server | Check the real initialized MCP connection | Start each generated server and compare its build, required operations and phase contracts using the existing client | Both expected builds pass before any dependent write | pass | Both generated MCP servers initialized in disposable host settings and reported the expected build and required workflow capabilities. | [live-server (Cortex 494eb103a94a)](../../../../tests/integration/test_plugin_verification.py)
- [required] stale-server | Reject misleading compatibility signals | Return healthy legacy data or serve an older build with the same version and tool count | Unknown and mismatched results prevent activation and name the missing evidence | pass | Legacy, incomplete, malformed and mismatched responses failed the compatibility check before any tool call. | [stale-server (Cortex 494eb103a94a)](../../../../tests/workflows/test_workflow_client.py)
- [required] repeatable | Preserve user installations | Repeat the check with isolated host settings and compare sentinel state, logs and output | The same inputs yield the same verdict with no user state changes or exposed secrets | pass | Repeated controlled probes agreed. Real launch tests preserved host settings and failures masked sentinel data. | [repeatable (Cortex 494eb103a94a)](../../../../tests/tools/test_plugin_package_check.py)

## Testing Strategy

Extend `tests/tools/test_plugin_package.py` and the real stdio launch fixture. Exercise both hosts and compare a passing bundle with independent single-fault controls. Use Arrange, Act, Assert for unit, integration and negative cases. Require at least 95% coverage of changed code through the Cortex quality gate. Record observed results against each criterion. Keep existing project checks and avoid blanket skips. Use standalone `# AI:` comments above non-obvious implementation decisions.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| An invalid package could validate itself | Derive expectations from independently selected build inputs. |
| The launcher may resolve a different wheel | Verify both configured references and observed runtime identity. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
