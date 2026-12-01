---
title: Preserve single Cortex commit verification across client disconnects
status: DONE
acceptance: 1
acceptance_baseline: 2eccd4b08e62d90f9924f65ed89d614fe518b46636120a2ac073aee8306724af
---

## Preserve single Cortex commit verification across client disconnects

### Problem

In TradeWing the first full ordered check finished green after 68 minutes,
with 11,713 tests passed and no failures. The client connection did not
survive through commit creation. The detached test job survived; the
in-memory final receipt did not. A second full pass was started for the
same staged candidate. Increasing a test timeout does not fix this.

### Work

Make a single, supervised native operation own ordered verification and
commit creation from the start, after explicit commit authorization.
The job must outlive the triggering client connection, keep its own
verifier authority, and expose reconnectable status. Do not reuse a loose
green report or let clients supply receipts. Keep exact checks for repo,
branch, HEAD, index and tree before commit; preserve standard Git hooks and
the existing reference guard. Do not push.

### Acceptance Criteria

- Reproduce the disconnect after launch, reconnect, and obtain the local
  commit SHA with exactly one full ordered suite invocation and no push.
- An unchanged green job can be resumed without a second suite, even when
  no original client connection remains. Concurrent retry is idempotent.
- Test failure, an expired or wrong job, or a changed branch, HEAD, index,
  or tree cannot produce a commit. Never silently rerun the full suite.
- Prove this through the supported entry point using an instrumented tiny
  repository; do not require two full TradeWing suite runs for verification.

### Validation

Run targeted Cortex tests for the workflow, with an integration test that
counts worker launches and explicitly disconnects the triggering client.

### Change History

### 2026-12-01T18:38:38Z — agent

## Acceptance criteria added

- [required] single-suite | Disconnect and reconnect to retrieve the local commit SHA without pushing | Instrumented tiny repository through the quality gate | == 1
- [required] retry | Resume unchanged green job and handle concurrent retries idempotently | Call the same job from independent callers | Original job and SHA without another suite
- [required] rejection | Reject test failure, expiry, wrong job, or branch, HEAD, index, or tree drift | Controlled failure and candidate mismatch tests | No commit and no automatic suite retry
- [required] entry-point | Validate via the supported entry point in a tiny repository | Targeted Cortex integration tests | No TradeWing suite required

## Reason

Record the existing prose acceptance criteria in the required structured format.

## Success Criteria

- [required] single-suite | Disconnect and reconnect to retrieve the local commit SHA without pushing | Instrumented tiny repository through the quality gate | == 1 | pass | 1 | [Disconnected-caller fixture](../../../../tests/unit/test_pre_commit_final_tree.py#L417)
- [required] retry | Resume unchanged green job and handle concurrent retries idempotently | Call the same job from independent callers | Original job and SHA without another suite | pass | Concurrent callers observed the same running job. A new caller retrieved the original local commit SHA after the launcher exited, and the suite marker contained one invocation. | [Disconnected-caller fixture](../../../../tests/unit/test_pre_commit_final_tree.py#L417)
- [required] rejection | Reject test failure, expiry, wrong job, or branch, HEAD, index, or tree drift | Controlled failure and candidate mismatch tests | No commit and no automatic suite retry | pass | Wrong job, failed suite and staged drift produced no authorized commit. Expiration and each repository, branch, HEAD, index and tree identity change were rejected. | [Candidate drift and expiration tests](../../../../tests/unit/test_pre_commit_final_tree.py#L445)
- [required] entry-point | Validate via the supported entry point in a tiny repository | Targeted Cortex integration tests | No TradeWing suite required | pass | The targeted Cortex gate exercised the native quality gate, detached ordered workflow and Git reference guard in the instrumented temporary repository. | [Disconnected-caller fixture](../../../../tests/unit/test_pre_commit_final_tree.py#L417)
