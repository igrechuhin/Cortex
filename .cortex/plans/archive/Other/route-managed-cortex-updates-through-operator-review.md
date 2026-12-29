---
title: "Route managed Cortex updates through operator review"
component: "managed-update-review"
work_type: feature
status: DONE
priority: High
created: 2026-12-28
depends_on: ["unify-the-operator-decision-queue-in-cortex"]
execution: agent
acceptance: 1
acceptance_baseline: fc3e5dfdb71afd8b9fff51cbcb5f76d96e53bdc4fc453270636a7722323ccc88
---

## Goal

Raise one durable review request for each managed Git update requiring operator action and promote only independently verified installations.

## Context

The user selected review gates for the existing Git main updater. In `src/cortex/setup/updates/checkout.py`, `_advance` defers a changed Synapse pin. In `candidate.py`, `_assemble_candidate` defers changed host assets or hooks. `scheduler.py` currently passes both through `record_failure`. A review wait needs a durable identity and distinct retry behavior.

## Scope

**in_scope**

- Synapse pin changes, changed host policy and assets, request deduplication, bounded change summaries, queue and `update_status` visibility.
- Scoped approval, deferral, rejection, supersession, restart, validation and safe activation in the managed update path.

**out_of_scope**

- No automatic host trust, silent reinstall, unreviewed submodule movement, live installation edits during development, changes to the Git source or weakening of ordinary checkout guards.
- No new MCP tools. Extend existing operations only.
- No Git worktrees, clones or additional repository checkouts for coding, tests or experiments. Work sequentially in the existing checkout.

## Approach

Distinguish temporary errors, human review, staged releases awaiting connection and terminal rejection. Persist the review key and evidence under the installation lock. Include installation, host, target commit, reason and previous and proposed pin or policy digests. Preserve the last working package while waiting. Check branch movement at the normal bounded interval without repeating assembly for an unchanged pending request.

## Implementation Steps

1. Classify review conditions in `checkout.py` and `candidate.py` before generic retry handling. Capture pin differences before source movement and preserve the actual checkout state if host review arises after assembly.
2. Store one durable request for each exact review subject through the shared contract. Show target SHA, reason, old and new pin or policy, affected assets or hooks and required host action through the queue and `tools/session/update_status.py`.
3. Update `_due`, `_refresh` and `run_update` to distinguish bounded ref checks from build retries. Reuse valid retained evidence. Supersede a changed target or policy, reject old responses and respect rejection, defer and pause.
4. On verified approval, recheck current target, local state, pin, scope, host policy, trust and any required reinstall independently. Revalidate the exact package and the actual new connection in `activation.py` before promotion.
5. Document review and recovery in `docs/guides/plugins.md`. Exercise unchanged automatic updates and failed connection recovery in isolated fixtures.

## Verification Checklist

- [ ] Step 1. Inspect both deferral sites and `state.py`. Verify the original Git safety checks, installation ownership and previous release remain intact.
- [ ] Step 2. Compare status and queue results. Verify readable differences, privacy, stable IDs and explicit absence of a pending launch while waiting.
- [ ] Step 3. Count fetch, build, failure and request events across scheduler ticks, concurrent starts and restart. Inspect stale-response behavior after a new SHA.
- [ ] Step 4. Trace candidate verification, `confirm_launch` and fallback. Confirm no decision can substitute for host or submodule authorization.
- [ ] Step 5. Compare `tests/tools/test_plugin_updates.py`, candidate tests and `tests/integration/test_plugin_updates_stdio.py` with the documented lifecycle.

## Dependencies

Follows `unify-the-operator-decision-queue-in-cortex` in the agreed implementation sequence. Consume the unified decision queue, its underlying verified responses and the existing managed updater.

## Success Criteria

- [required] classification | Separate temporary failures from durable review | Simulate network loss, an occupied checkout, a changed pin and a changed hook | Temporary conditions keep bounded retry behavior while review cases enter a distinct wait without increasing the failure count | pass | Pin drift stopped before the merge. Changed startup code held the sealed candidate after assembly. Neither increased failures, and transient errors retained backoff. | [classification tests (Cortex df31b8494cd7)](../../../../tests/tools/test_update_review.py)
- [required] identity | Deduplicate exact review subjects | Repeat checks concurrently and after restart across two installations with equal target SHAs | One request exists per installation, host, target, reason and old and new material pair with no cross-installation consumption | pass | Concurrent checks and recovery after a lost installation write reused a single request. Two installations at the same target received distinct IDs and digests. | [identity tests (Cortex df31b8494cd7)](../../../../tests/tools/test_update_review.py)
- [required] details | Show actionable differences | Inspect both review types in the queue and update status | Both identify the same target and request, explain the pin or asset change and name the next required action without exposing secrets | pass | Queue and update status matched on target, review ID, digest, affected hosts and required action for both changes. The managed decision route accepted only a verified response. | [details tests (Cortex df31b8494cd7)](../../../../tests/tools/test_update_review.py)
- [required] idle | Avoid repeated assembly while waiting | Advance several scheduler intervals and restart with the same target, then defer or reject | No repeated candidate build or duplicate request occurs and the prior working package stays active | pass | Repeated ticks, pause, deferral and rejection kept the working package, one request and one fetch without reassembly. | [idle tests (Cortex df31b8494cd7)](../../../../tests/tools/test_update_review.py)
- [required] supersede | Invalidate unrelated approval | Change the target SHA, pin, reviewed policy or installation after submission | Old answers cannot activate a changed candidate and new review evidence has a distinct identity | pass | Changing the target, pin, bootstrap, policy, wheel or attestation made the prior answer unusable. A new ID stayed pending. | [supersede tests (Cortex df31b8494cd7)](../../../../tests/tools/test_update_review.py)
- [required] authority | Preserve independent prerequisites | Approve a request while withholding submodule review, host trust or required reinstall and repeat with a dirty checkout | The affected step remains blocked, protected sources stay untouched and no approval bypasses a host action | pass | Missing trust, reinstall, pin evidence, a clean checkout or the review checkpoint prevented activation. The prior package stayed available. | [authority tests (Cortex df31b8494cd7)](../../../../tests/tools/test_update_review_launch.py)
- [required] promotion | Verify the actual running update | Satisfy all prerequisites and test matching, stale and failed MCP connections | Only the exact verified candidate becomes active after a matching connection and failures retain or restore the previous working release | pass | Matching managed launches promoted only after a compatible reply. Stale builds and bad checksums fell back over real stdio, and tests also caught drift after connection. | [promotion tests (Cortex df31b8494cd7)](../../../../tests/integration/test_plugin_updates_stdio.py)
- [required] ordinary | Preserve unattended safe updates | Run an unchanged-policy update and a paused cycle with simulated Git and disposable host settings | The ordinary update needs no review, pause is respected and unrelated settings and source edits remain intact | pass | Two unchanged-policy automatic cycles staged and promoted their candidates. Paused cycles suppressed new work and checkout guards preserved edits. | [ordinary tests (Cortex df31b8494cd7)](../../../../tests/tools/test_plugin_updates_candidates.py)

## Testing Strategy

Use simulated Git observations, controllable time, isolated Codex and Claude configurations, stubbed trust evidence and real local stdio fixtures. Count builds and review events. Never alter live packages or user repositories during tests. Use Arrange, Act, Assert for unit, integration and negative cases. Require at least 95% coverage of changed code through the Cortex quality gate. Record observed results against each criterion. Keep existing project checks and avoid blanket skips. Use standalone `# AI:` comments above non-obvious implementation decisions.

## Risks and Mitigation

| Risk | Mitigation |
| --- | --- |
| Waiting could suppress discovery of newer commits | Keep bounded ref checks separate from candidate assembly. |
| Reviewed metadata may drift before launch | Revalidate the full subject and host evidence, then require a verified connection. |

## Change History

_No revisions recorded yet — enrich or edit implementation steps to append history._
