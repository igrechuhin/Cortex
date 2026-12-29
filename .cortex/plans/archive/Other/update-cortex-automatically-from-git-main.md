---
title: "Update Cortex automatically from Git main"
component: "automatic-updates"
work_type: feature
status: DONE
priority: Critical
created: 2026-12-28
depends_on: ["verify-cortex-plugin-packages-against-the-running-server"]
execution: agent
acceptance: 1
acceptance_baseline: a96bf92b99186280d05289209714bce73ead72f3cfd0070723cc80148d8aab08
---

## Goal

Keep installed Cortex current by automatically checking the main branch of [igrechuhin/Cortex](https://github.com/igrechuhin/Cortex) through Git and activating a validated build for future sessions.

## Context

The user chose a maintained local copy and Git checks against `https://github.com/igrechuhin/Cortex`, branch `main`. Reuse the existing Cortex checkout. A package version can stay unchanged for many commits. The current Codex launcher can point to a fixed wheel outside the cache. Updating the source alone leaves that installation stale.

## Scope

**in_scope**

- One-time onboarding from a fixed wheel, automatic recurring checks, safe fast-forward of the existing local Cortex copy, local assembly, validation, activation and recovery.
- Installed Codex and Claude packages through supported host interfaces, bounded status and retry diagnostics, a pause control and documentation.

**out_of_scope**

- No dependency on a release, GitHub API or published CI artifact. Do not update a consumer repository or select an update source from its working directory.
- No force operations, stash, reset, branch switching, automatic commits, pushes, direct host cache edits, trust bypass or forced restarts.
- No Git worktrees, clones or additional repository checkouts for coding, tests or experiments. Work sequentially in the existing checkout.

## Approach

Bind an installation to one trusted local Cortex root outside project-controlled configuration. Use an installation-level lock and bounded background Git check independent of MCP initialization. Compare fetched, checked-out, candidate and active commit IDs separately. Keep the last verified package available while building the next one. Only successful verification of the host launch and runtime permits promotion.

## Implementation Steps

1. Provide a supported one-time setup for older pinned launchers. Bind the existing main checkout and canonical remote, capture the working package and configure repeat checks with a pause option. Keep the updater independent of the wheel it replaces.
2. Trigger a rate-limited background check automatically. Serialize concurrent starts, bound network waits and use noninteractive Git fetch for the exact main ref. Verify remote identity and compare commit IDs even when package versions match.
3. Defer on a busy or dirty checkout, local commits ahead, divergence, wrong branch, changes to staged or untracked files, unsafe submodule state or active tasks using the source. Recheck under the lock and advance clean main only by fast-forward to the pinned fetched commit. Respect the recorded Synapse revision.
4. Run the existing Cortex checks and assemble a separate immutable package from that exact revision and its pinned inputs. Verify both host assets and live candidate capabilities using the preceding plan. Reject changed inputs. Retry a failed build even when local HEAD already equals the remote.
5. Switch the managed launch target automatically for future sessions at a safe boundary. Preserve open sessions, record durable activation state and verify the next actual connection. Restore the previous working package on startup or compatibility failure. Surface required host review or restart without claiming success.
6. Expose the active, available and pending commits, last outcome, deferral reason and next retry through existing diagnostics. Document setup, pause, recovery and trust boundaries in `docs/guides/plugins.md`.

## Verification Checklist

- [ ] Step 1. Trace current launch references from `plugin_package.py` and `plugin_server.py`. Confirm the setup retains host trust, custom settings and unrelated plugins.
- [ ] Step 2. Inspect Git arguments and working directory. Test simultaneous callers, no network, no changes, wrong remote, missing ref and repeated failures with backoff.
- [ ] Step 3. Compare HEAD, branch, index, user files and submodules on every deferral. Simulate a moved ref or intervening edit between discovery and application.
- [ ] Step 4. Trace candidate identity into the wheel, bundled Synapse, generated assets and actual MCP response. Confirm an unverified build never becomes active.
- [ ] Step 5. Inject crashes before and after promotion, failed health and legacy replies. Check recovery without rewinding source history, partial host updates or orphaning the previous package.
- [ ] Step 6. Verify two consecutive automatic updates after initial setup and compare all user-owned state across success, pause, failure and retry.

## Dependencies

Follows `verify-cortex-plugin-packages-against-the-running-server` in the agreed implementation sequence. Consume the package and runtime checks from the preceding plan. Git is the update source. Existing local checks remain authoritative for candidate validation.

## Success Criteria

- [required] bootstrap | Adopt an existing fixed-wheel installation once | Use disposable Codex and Claude configurations and a simulated trusted checkout | Both retain their original working package and schedule subsequent checks without repeated manual installation | pass | Captured both working fixed-wheel packages, preserving original wheel and custom uv directories. Disposable enrollment left user settings intact. | [bootstrap (Cortex 494eb103a94a)](../../../../tests/tools/test_plugin_updates.py)
- [required] git-main | Discover updates by exact Git revision | Simulate two newer main commits sharing one version and then an unchanged ref | Both updates are detected in order through Git and the unchanged revision causes no redundant activation | pass | Two scripted main revisions with the same package version were detected in order. The next unchanged ref caused no activation. | [git-main (Cortex 494eb103a94a)](../../../../tests/tools/test_plugin_updates_candidates.py)
- [required] bounded | Keep startup responsive | Exercise concurrent starts, network loss, timeout, pause and retry | One updater owns the check, MCP initialization proceeds and retry timing remains bounded | pass | Nonblocking installation locking, detached startup, noninteractive Git deadlines, pause and bounded retries passed. | [bounded (Cortex 494eb103a94a)](../../../../tests/tools/test_plugin_updates.py)
- [required] source | Protect local work and downstream projects | Exercise an unrelated working directory, wrong remote or branch, local edits, staged and untracked changes, divergence, unsafe submodules and a busy checkout | No consumer project is updated and every unsafe case preserves local state with a specific reason | pass | Wrong branch or origin, dirty or occupied checkout, ahead or diverged history, active tasks and submodule drift each deferred without a merge. | [source (Cortex 494eb103a94a)](../../../../tests/tools/test_plugin_updates.py)
- [required] fast-forward | Advance only to the verified target | Simulate clean main, a moving remote and a concurrent local edit | Only the pinned fast-forward is eligible and any changed local precondition defers application | pass | One fast-forward targeted the pinned SHA. Moved refs and intervening edits were refused. | [fast-forward (Cortex 494eb103a94a)](../../../../tests/tools/test_plugin_updates.py)
- [required] candidate | Validate the exact new build | Inject mismatched Synapse, stale wheels, failed checks and changed inputs, then retry with local HEAD already current | Each faulty candidate stays inactive and the repaired candidate can still be adopted | pass | Failed checks, stale inputs, mismatched pins and incomplete verification prevented activation. A repaired candidate could retry at unchanged HEAD. | [candidate (Cortex 494eb103a94a)](../../../../tests/tools/test_plugin_updates_candidates.py)
- [required] activation | Update future sessions automatically | Keep one session open through two successful cycles and initialize new host connections | The old run finishes on its original build and new sessions report the expected verified revisions | pass | Two managed promotions used same-version wheels with distinct measured builds. The original connection and wheel retained their initial digest during both promotions. | [activation (Cortex 494eb103a94a)](../../../../tests/integration/test_plugin_updates_stdio.py)
- [required] fallback | Recover the previous working package | Interrupt each activation boundary and inject a failed or incompatible startup | Recovery selects the last verified build, preserves project state and reports the failure without destructive Git operations | pass | Interrupted activation and failed startup or health checks selected the original release. Rejected child connections closed before fallback. | [fallback (Cortex 494eb103a94a)](../../../../tests/tools/test_plugin_updates_launch.py)
- [required] host-policy | Respect installation ownership and trust | Change a hook requiring review and compare settings, memory, plans, history and unrelated plugins | Approval stays pending where required and no user-owned state is overwritten or falsely reported as updated | pass | Changed startup hook code or static host assets deferred for review. Configuration and trust remained with the host. | [host-policy (Cortex 494eb103a94a)](../../../../tests/tools/test_plugin_updates_candidates.py)

## Testing Strategy

Use scripted Git ref and process responses, a controllable clock, disposable plugin packages and isolated host configuration. Exercise a real stdio handshake with generated commands. Keep the live checkout, remote, installations and host caches untouched during tests. Use Arrange, Act, Assert for unit, integration and negative cases. Require at least 95% coverage of changed code through the Cortex quality gate. Record observed results against each criterion. Keep existing project checks and avoid blanket skips. Use standalone `# AI:` comments above non-obvious implementation decisions.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| A fetched branch may move during validation | Pin the observed commit and verify it again before activation. |
| A failed build may leave source ahead of the active package | Track both revisions independently and retry the unactivated revision. |
| The host may cache launch commands or require approval | Verify the actual new connection and retain the previous package until activation succeeds. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
