# Cortex dependency selection trial

## Decision

Keep the existing full verification. In all three cases the dependency graph reached all 9,668 test IDs. Selection added work and removed no tests. A small probe gave an earlier partial result, but the controlled comparison showed that such a probe can miss a failure. This trial gives no basis to deploy the selector.

## Inputs

On 2026-12-27 the trial used the current Cortex checkout at `75bfeb3bb303d19d432d2fdba3f734a61b4b8e36` with local changes for runtime identity and the observer. It ran on macOS 27.2.1, arm64, Python 3.13.14 and Apple Swift 6.4.4. Only the Python suite was timed. The Swift checks used fixtures on this host.

Each case used the first parent and the specified revision as a query against this same working tree. No historical version ran. Git supplied both sides of each change, with rename detection disabled. The observer compared the syntax trees of top-level functions and classes. It retained the file dependency for module effects and moves.

| Case | Query | Paths | Python files | Changed definitions | Direct test IDs | Observed test IDs | Closure |
|---|---|---:|---:|---:|---:|---:|---:|
| 1 | `00537b2e` to `c3765f5c` | 5 | 4 | 18 | 25 | 223 | 9668 |
| 2 | `c7364d98` to `229953cc` | 8 | 8 | 11 | 82 | 26 | 9668 |
| 3 | `229953cc` to `75bfeb3b` | 155 | 126 | 741 | 809 | 2333 | 9668 |

Direct IDs belong to changed test files. Observed IDs called at least one changed definition in the trace. The sets can overlap. The current inventory contained no new IDs after tracing.

The test-only observer in `tests/workflows/dependency_trial.py` followed imports, parent packages and observed calls in reverse to find tests that could use each changed file. All three queries reached `tests/conftest.py`. The broad import paths and shared setup linked all tests before the fallback rules ran. The traces cannot exclude an unobserved branch.

The observer treated every Python call as potentially rebound. This conservative rule applies to the whole index. 1,506 of 1,616 files contained a call or wildcard import. Each query also reached shared setup. Cases 1 and 3 included paths outside the index. Any of these conditions required full verification.

For example, case 1 reached `tests/conftest.py` from `src/cortex/core/models/_enums.py` through `src/cortex/core/models/__init__.py`. Each query reached 19 files with 21 potential dynamic sites. A separate syntax check found 20 calls named `getattr` and one named `eval` with a nonliteral argument. These counts describe source code. They cannot show which targets ran.

## Measured feedback

The traced baseline used job `dd4a89f4aaa3` and took 355.903 s in the gate and 359.348 s including process startup and input checks. During setup, execution and teardown, Python monitoring recorded 452,005 distinct pairs of test ID and definition. This run supplied the observations. It cannot isolate tracing overhead from normal run variation.

One index served all three cases. It took 2.582 s to prepare, including 0.173 s to read inputs, 2.361 s to build and 0.048 s to write. No update was needed. The index used 32,425,568 bytes. The raw traces used 31,734,565 bytes and the three predictions used 3,091,019 bytes. The temporary observation directory used 101,894,508 bytes in total before disposal, including logs and helper code.

All predictions were fixed before the first probe. The safe selection was the full inventory in every case, so there was no smaller safe run to time. Each case used a separate diagnostic probe and then a fresh full run. The probe used the first eight distinct changed test file names in sorted order, or all names if fewer. Its result had selected scope only.

| Case | Select (s) | Probe passed | First probe result (s) | Probe gate (s) | First full result (s) | Full gate (s) | Missed failures |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1 | 0.295 | 25 | 52.413 | 55.382 | 64.503 | 411.073 | 0 |
| 2 | 0.502 | 82 | 62.585 | 121.589 | 67.137 | 355.510 | 0 |
| 3 | 4.422 | 173 | 55.036 | 89.442 | 69.068 | 368.140 | 0 |

Selection includes Git reads, lookup and saving the prediction. First result means the first completed test reported to the runner controller, timed from gate submission. An agent waiting for the gate receives the result at gate completion. The gate includes checks and polling. Runner time covers the test session alone.

With the index ready, time from selection to the first probe result, including server startup, was 55.248, 67.102, 62.033 s for cases 1, 2 and 3. The first full results took 67.039, 69.636, 71.688 s from server startup.

| Case | Probe job | Full job | Probe runner (s) | Full runner (s) | Select + probe wall (s) | Full wall (s) | Select + both runs (s) |
|---|---|---|---:|---:|---:|---:|---:|
| 1 | `9314246cb13f` | `d23c368a9bf2` | 4.503 | 349.401 | 59.135 | 415.593 | 474.728 |
| 2 | `89e18cb77bc3` | `c3952921d825` | 60.488 | 294.747 | 127.027 | 358.966 | 485.994 |
| 3 | `e2a3e83c8951` | `3e88b404c31a` | 31.548 | 306.173 | 97.445 | 371.776 | 469.221 |

Wall time includes starting a fresh server and checking inputs. Running the probe before the required reference adds the entire selection and probe time shown above, plus the one-time trace and index costs. The cases ran sequentially on one host with warm files and no test evidence reuse. These single observations do not establish a speedup.

## Reference checks

Each full run collected 9,668 IDs on each of four workers. All 9,664 applicable tests passed. Four existing conditions matched the baseline by ID and reason. Three tests require the absent legacy selection prompt and one requires local rules. These four tests supply no execution evidence. There were no additional skips. Every probe executed exactly its frozen IDs. No shared result differed. The full runs had no failures, so zero observed misses is weak evidence.

Every run used `force_fresh`. Only the probes used `test_filter`. The random seed was 20261227. Full options were `tests/ -v --cov=src/cortex --cov-report=xml --cov-report=term --cov-fail-under=90 -n auto -m 'not slow'`. Probe options were `tests/ -v --no-cov -k EXPRESSION -m 'not slow'`. The two scopes differ in coverage and parallelism. No probe supplied a final pass.

Before and after each run the observer compared the revision, Git index, 1,861 file entries, platform, Python version and an environment digest. It included tracked and untracked paths, ignored inputs under source, tests, docs and scripts, file presence, link targets, installed versions, selected environment settings, helper code, Swift version and submodule status. It excluded the Cortex state directory, bytecode and desktop metadata. Unmeasured external inputs remain unknown.

The following values use SHA-256. ID sets use sorted IDs with one line feed after each ID. Each change list uses `git diff --name-status --no-renames` between the two objects.

- Loaded build `012b13cd2ad42ea7a776c11f68cd9099702b453fade77418101c069e96b2a2ee`
- Input snapshot `58a46d64b3d288fadae80fbd66044d1edc876297cef2087de29dcb7bbbb5aaf2`
- Environment `dcbf194f9e0b9bbc858e084c456c41fa10990858035ee7e719f651edd47bfe3a`
- Full inventory and safe predictions `9ee3b0936a14b60b5fdee429c2e76f7161e0a1fdfab0dfb5b53d0c6397dfe901`
- Executed full IDs `69bd58c33d0c228e418eeaadd78809623bfab75382723a19cec47b025c509b1e`
- Case 1 change list `1fe348958f0a6b1caae37274cb5cb8676927c8995c0758bd9f9e0d96091ee60b` and probe IDs `c5bcfe8f38cb2aa4956248088b2bdd47eec0585fb43cd968063d9fb781cd6beb`
- Case 2 change list `ed2655156f6ebeba963a5167f6dee4bcbe5647376556160fc573c85af7ed68c7` and probe IDs `7a892d45b3c637e53398aeff2cf1ac7a3e6504a73952af89b96002ad3f460e00`
- Case 3 change list `4de5cf9ae5767d011f40ba5d237ab8359b90617edb289039cb2d1ff050d0c5c5` and probe IDs `a540efc14229fab42a4a015f1646ea32b1251ab1b67e0ae2cb0a33ef502e9f99`

## Counterexamples

The isolated fixture injected two failures. The probe detected `tests/test_two.py::test_called`. Comparison with the full fixture found the omitted failure `tests/test_one.py::test_loaded`. These are synthetic failures. No real suite results were changed.

The controls covered an added test, a removed test, a shared import, fixture setup, a rename, deletion, an absent file, a generated file, an ignored input, configuration, dynamic calls and resources. The selector included new test IDs. Unknown inputs and changes to toolchain, environment or resource digest required full scope. A Swift source path could be narrow, while a package manifest forced full scope. Switching the fixture from arm64 to x86_64 invalidated the identity. No Intel machine was used.

The comparison rejected stale or filtered references, input drift, missing IDs and unexpected skips. The focused gate `cc7c02ee9231` passed all 26 controls. Separate statement coverage measured 139 of 139 observer statements and 81 of 81 test statements. Coverage here verifies the harness only.

An initial development check found an overlong function and a spelling error. The corrected harness passed the focused check before tracing. The three measured comparisons were valid on their first attempt.
