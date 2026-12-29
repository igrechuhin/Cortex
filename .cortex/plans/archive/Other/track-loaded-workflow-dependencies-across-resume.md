---
title: "Track loaded workflow dependencies across resume"
component: "workflow-dependencies"
work_type: fix
status: DONE
priority: High
created: 2026-12-28
depends_on: ["update-cortex-automatically-from-git-main"]
execution: agent
acceptance: 1
acceptance_baseline: a3c7ac6210b2b640d99ab74ec534fdcf27267fa0496540d48ddd85e7b7682e06
---

## Goal

Bind workflow continuation to the files actually loaded for the run, including indirect dependencies and packaged instructions.

## Context

The user selected DFL resource tracking for Cortex. `WorkflowIdentity._workflow_sources` currently infers `do.md` and `do.wf.js` for implementation. `src/cortex/setup/plugin_package.py` builds the native Do entry from `do-loop.md`. Additional prompt sources are caller supplied. This plan closes the gap between the recorded inputs and the executed procedure.

## Scope

**in_scope**

- Source and packaged entry points, loaded child procedures, rules, templates, scripts, workspace inputs and run artifacts used as dependencies.
- Preview, initial capture, runtime additions, resume and historical inspection using the existing workflow identity and history stores.

**out_of_scope**

- No new workflow language, broad directory fingerprinting, automatic execution of referenced files or changes to rerun authorization.
- No Git worktrees, clones or additional repository checkouts for coding, tests or experiments. Work sequentially in the existing checkout.

## Approach

Use typed origins for packaged resources, project files and run artifacts. Reuse `SourceIdentity`, `WorkflowOptions` and the loader pattern for inherited schemas. Record logical location, allowed origin, resolved target and content digest as each dependency becomes known. Keep explicit source declarations compatible. If a required dependency cannot be verified, withhold continuation and explain the missing evidence.

## Implementation Steps

1. Trace loader paths from native hosts and source workflows through `workflow_identity.py` and `plugin_package.py`. Share authoritative entry mappings and define how hosts report additional resources.
2. Capture direct and indirect dependencies at load time. Enforce canonical boundaries, bounded recursion, duplicate handling and atomic persistence of late inputs before dependent work.
3. Use the shared resolver in preview and capture. Revalidate every recorded input before continuation through `workflow_recovery.py`. Keep inspection independent of the current installation.
4. Document automatic coverage and explicit input fallback in `docs/api/tools.md`. Add public restart scenarios for bundled and project inputs.

## Verification Checklist

- [ ] Step 1. Compare Do, Commit and their applicable native and script paths with the packaged files. Confirm deployed prompts resolve within the correct package.
- [ ] Step 2. Re-read `workflow_history.py` and loader changes. Check scoped names, cyclic references, retargeted links and incomplete writes.
- [ ] Step 3. Trace `verify_run` and historical reads after package replacement or removal. Check old records and unknown dependencies.
- [ ] Step 4. Review the guide and test traces for unchanged, changed, moved and missing inputs.

## Dependencies

Follows `update-cortex-automatically-from-git-main` in the agreed implementation sequence. Reuse workflow identity and execution history and the verified package inventory.

## Success Criteria

- [required] actual-entry | Bind the procedure used by the host | Exercise packaged Do and source Do and change only the selected entry | A changed do-loop.md blocks native continuation even if do.md is unchanged | pass | Generated Claude and Codex Do bind the skill and do-loop.md. Commit binds commit.md. Changing the selected source or script refused continuation while its unused sibling could change. | [actual-entry (Cortex 494eb103a94a)](../../../../tests/experience/test_workflow_identity.py)
- [required] transitive | Record indirect and late inputs | Load nested templates, rules and scripts, restart and change each independently | Every consumed input is checked and an unused sibling edit has no effect | pass | A late package template, project rule and run script survived restart. Changing each input separately denied exact resume. The unused do.md sibling had no effect. | [transitive (Cortex 494eb103a94a)](../../../../tests/workflows/test_mcp_restart.py)
- [required] origins | Enforce resource boundaries | Use identical relative names in all three scopes, retarget links to identical bytes and attempt an escape | Origins stay distinct and changed targets or escapes are refused | pass | A shared relative name produced three scoped identities. Duplicate reads coalesced. Same-byte symlink target changes, traversal and out-of-root files were refused. | [origins (Cortex 494eb103a94a)](../../../../tests/experience/test_workflow_dependencies.py)
- [required] persistence | Fail safely on incomplete evidence | Interrupt a late dependency write and load legacy or corrupt records | No unverified continuation or repeated side effect occurs | pass | Both interrupted SQL updates and silently dropped updates denied the next worker. Missing load evidence and corrupted history prevented resume. No worker or output repeated. | [persistence (Cortex 494eb103a94a)](../../../../tests/experience/test_workflow_dependencies.py)
- [required] history | Preserve read-only inspection | Remove the original package after a run and read its timeline and resume decision | History remains readable and continuation reports unavailable inputs without launching work | pass | After package removal a third server returned the same run timeline. Exact resume reported the package unavailable. No worker output appeared. | [history (Cortex 494eb103a94a)](../../../../tests/workflows/test_mcp_restart.py)
- [required] compatibility | Preserve declared sources and preview behavior | Compare preview and initialization for identical known inputs with explicit sources | Both use matching dependency identities and preview creates no run | pass | Preview left the workspace untouched and matched the initialized identity digest with declared project and prompt sources. Live phases retained policy changes while resume enforced the recorded settings. Both previous fixed launchers enrolled and refused unexpected environment changes. | [compatibility (Cortex 494eb103a94a)](../../../../tests/experience/test_workflow_recovery.py)

## Testing Strategy

Extend `tests/experience/test_workflow_identity.py` and `tests/workflows/test_mcp_restart.py` with controlled source trees and generated package fixtures. Check persistence without storing file bodies or secrets. Use Arrange, Act, Assert for unit, integration and negative cases. Require at least 95% coverage of changed code through the Cortex quality gate. Record observed results against each criterion. Keep existing project checks and avoid blanket skips. Use standalone `# AI:` comments above non-obvious implementation decisions.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| A host may read files outside the server | Define a bounded host evidence contract and treat incomplete required inputs as unknown. |
| A changed resource may block unrelated work | Restrict comparison to actual and expressly declared dependencies. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
