# Cortex workflow recovery study

## Decision

Keep the combined recovery study optional. It found no disagreement with Cortex in 44 states and 129 transitions. It detected all three injected faults. That improves coverage of specific combinations in the selected sample. It does not demonstrate an additional defect in Cortex or justify another mandatory gate.

Run on 2026-12-27 in the current Cortex checkout, based on `75bfeb3b` with the two preceding plans applied. The study made no changes to production code or gate policy. Its commit writer was inert.

## Baseline

Before the experiment, Cortex job `857fcd595db6` passed the focused baseline in 70.762 seconds. The later instrumented comparison reran the same 16 baseline cases with the nine study cases. Paths in the table are relative to `tests/`.

| Module | Evidence and scope |
|---|---|
| `unit/test_quality_workspace_ownership.py` | Ran two cases. A retry reuses one live job. Two server processes start one worker. |
| `unit/test_quality_workspace_recovery.py` | Ran five cases. A different owner, mismatched attempt, legacy lease, missing receipt or unavailable liveness check prevents lease replacement. |
| `unit/test_pre_commit_final_tree.py` | Ran seven cases. A receipt binds the run, candidate and issuing authority. Six incomplete or unsuccessful results receive no receipt. |
| `tools/test_phase_result_publication.py` | Ran one case. Replaying a lost response preserves the receipt and evidence bytes. |
| `workflows/test_mcp_restart.py` | Ran one case. Two restarts retain the run and step, change the attempt, consume the budget and refuse an existing output. |
| `unit/test_pre_commit_ordered_recovery.py` | Inspected the three report recovery cases. They require the same revision and one suite execution. Excluded from the focused baseline because their fixture creates Git commits. |

In a separate baseline run, job `04f0a44dac9d` passed in 71.51 seconds. Temporary observers recorded no calls in the 16 test bodies to the final adapter's `envelope_owned`, `verify_worker_proof` or `staged_final_preparation_complete` references. The observers forwarded all decisions unchanged. They measured the test process only. This is a reachability comparison, not a mutation score for the full project. Other tests, including `unit/test_pre_commit_final_adapter.py`, cover related proof and preparation checks.

## Model and observed behavior

The model uses two logical owners, one run, at most two attempts, a candidate and a replacement. The independent transition table in `tests/workflows/recovery_trial.py` also tracks worker state, expiry, reply loss, receipt identity, required phases and commit count. Refusal leaves the expected state unchanged.

| Events | Expected action and observation |
|---|---|
| Claim, compete, start | A wins the lease. A competing request cannot replace it. The first attempt starts. |
| Timeout, owner loss, expiry, adoption, retry | Adopt only after the original owner and worker have stopped, with time left. Retry keeps the step and changes the attempt. |
| Current, foreign and late completion | Accept only a signed result for the current owner and attempt. Reject the previous owner after transfer. |
| Lost response and replay | Return the published result without a second effect. A public stdio fixture replayed the same result twice with the same receipt and unchanged event log. |
| Preparation, omitted phase, candidate change, commit | Require completed preflight, docs and candidate phases for the same tree. Only the complete case issues one write request. Repetition issues no additional write. |

`recovery_observer.py` runs real lease, resume and retry decisions. It records the adoption results for all eight combinations of worker liveness, ownership loss and expiry. `recovery_handlers.py` reconstructs each ordered final request in an isolated fixture. It uses real worker challenges and signed results, candidate checks and receipt decisions. A controlled clock tests current and expired evidence. The harness replaces process liveness, candidate capture and the Git writer at their boundaries. The old result has a matching owner and path so the challenge alone distinguishes attempts.

These are comparisons at protocol boundaries. The study does not replay every event against a single long-lived server. The ownership handoff uses an interrupted implementation step. It never retries an interrupted Git effect. Separate tests drive the published Commit workflow with a lost cleanup response and the public MCP result replay path.

## Bounded results

Stable breadth-first search compared all 19 event labels. It visited 44 distinct states, compared 129 transitions and found zero genuine differences. Six states at depth eight remained unexpanded. The 5,000-state limit was not reached. Longer traces, other process schedules and faults outside this model remain untested.

| Event | Count | Event | Count |
|---|---:|---|---:|
| claim | 1 | compete | 1 |
| start | 1 | finish | 2 |
| foreign | 5 | old | 1 |
| timeout | 5 | lose_owner | 4 |
| expire | 4 | adopt | 8 |
| retry | 1 | lose_reply | 13 |
| replay | 25 | prepare | 5 |
| no_preflight | 5 | no_docs | 5 |
| no_candidate | 5 | drift | 13 |
| commit | 25 | Total | 129 |

Named traces also covered contention followed by foreign and valid completion, timeout then transfer and retry, the old owner, a delayed result, duplicate delivery after response loss, all three individual phase omissions and a changed candidate.

## Fault injection and replay

Each control changes one adapter decision inside an isolated fixture. The table records its first difference in traversal order. Each listed trace passed with the ordinary decision restored. Two further replays in separate fixtures reproduced the same event, expected state and observed failure. Unrelated errors cannot satisfy a control.

| Injected fault | First failing trace | Observed difference |
|---|---|---|
| Accept a foreign owner | `claim start foreign` | Attempt 1 completed instead of remaining in progress. |
| Accept a previous attempt | `claim start timeout lose_owner adopt retry old` | Attempt 2 accepted the receipt from attempt 1. |
| Ignore missing preparation | `claim start finish no_preflight commit` | The mock writer received one request instead of zero. |

The named controls also detected missing docs and candidate phases separately. No production discrepancy required a separate replay.

## Cost and reproduction

Cortex job `063938dceaad` passed all nine quality categories and all 25 selected cases with no skips, errors or warnings. This was a filtered measurement. The gate took 79.503 seconds and the instrumented test session took 22.667 seconds.

| Test call bodies | Seconds |
|---|---:|
| Existing 16 baseline cases | 9.599 |
| Nine study cases combined | 4.241 |
| Search with unchanged handlers | 0.266 |
| Named sequences | 0.233 |
| Three injected controls with replay | 1.664 |
| Public stdio replay | 2.007 |
| Commit scenario | 0.069 |
| Two model tests | 0.002 |

Temporary statement instrumentation measured 374 of 375 helper statements and 468 of 470 statements across all four new files (99.57%). The two unexecuted statements handle an unexpected competing owner win and the replay of a genuine discrepancy. Timings include instrumentation and describe one run.

To repeat, pass `CORTEX_RECOVERY_STUDY=1` to a fresh local Cortex MCP process. Use `pipeline_handoff` with `operation="write_task"`, `pipeline="commit"`, `phase="checks"` and `data={"test_filter":"test_recovery_trial","force_fresh":true}`. Call `run_quality_gate()`. The study records the traversal and first differences as test properties. Without the flag, only the two small model tests run. No mandatory exploration or new project gate was added.
