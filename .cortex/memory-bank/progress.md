<!-- memory_type: milestone -->
# Progress Log

## 2027-01-01

- Prompt Capsules: verified full Cortex, deterministic source projection, median 46.8% static context reduction with all 24 frozen literal requirements. Opt-in only.
- Reviewed temporal decisions follow explicit committed dates; A-B-A, source provenance and legacy migration verified with 18 targeted cases.
- Implemented deterministic query expansion for memory search and L3 using explicit technical vocabulary. No models, extra dependencies or heavy data. Both frozen benchmarks meet improvement threshold.

## 2026-12-29

- **Suspend and resume workflows at operator decisions** - COMPLETE. Added durable workflow waits with paused execution budgets, absolute deadlines, verified branch selection and nested recovery. Three MCP processes confirmed one continuation per run. Full gate passed 10,038 tests with four skipped, 92.11% overall and 460 of 474 changed lines covered.
- **Unify the operator decision queue in Cortex** - COMPLETE. Unified five review sources behind a bounded project-authorized queue. Session, preview and graph now select independent work during waits and recognize READY entries. Full gate passed 10,078 tests with four skipped, 92.15% overall and 465 of 479 changed lines covered.
- **Route managed Cortex updates through operator review** - COMPLETE. Managed updates now preserve the working package while a changed Synapse pin or host policy awaits independent review. Queue and status show the exact changes. Activation rechecks the package, authorization and responding MCP server. Full gate passed 10,119 tests with four skipped, 92.18% overall and at least 96% of changed lines covered.
- <!-- memory_type: status -->
- <!-- memory_type: milestone -->
- <!-- memory_type: status -->
- <!-- memory_type: status -->
- **Adapt Demolab evidence research and operational presentation guidance** - COMPLETE. Published three task-scoped rules in Synapse 0639ccf and verified their content in Cortex and TradeWing. The Val-only chart matched all five values. The operator accepted the browser-only dashboard preview. The live mobile page still requires scrolling for source status and a maintenance warning. Cortex staged only the Synapse reference after startup verification. Full gate passed 10,149 tests, four skipped, with 92.22% coverage. All 12 focused tests passed after publication. [Delivery and live gap](../analyses/analysis-synapse-delivery-and-backuphub-preview-2026-12-29.md).
**Synapse publication and startup verification** - Published the three guidance rules and manifest in Synapse 0639ccf after the TradeWing gate ended. Normal startup and task-specific MCP reads verified both roots and all three hashes in Cortex and TradeWing. The browser-only preview fits the source state and alerts on the first screen. The deployed mobile page still requires scrolling. [Delivery checks](../analyses/analysis-synapse-delivery-and-backuphub-preview-2026-12-29.md).
**Adapt Demolab evidence research and operational presentation guidance** - PARTIAL. Added three task-scoped Synapse rules, verified local selection and the Val-only chart, and measured a mobile visibility gap on the read-only dashboard. Publication and fresh startup checks remain open. Full gate passed 10,149 tests with four skipped and 92.22% coverage. [Evidence](../analyses/analysis-synapse-research-and-operational-presentation-checks-2026-12-29.md).
**Cortex onboarding and workflow review** - COMPLETE. Simplified README and setup guides, aligned the published prompt inventory and developer checks, fixed CLI help and bridge startup, and preserved unreadable ownership records. The regular suite passed 10,136 tests with four skips and 92.21% line coverage. Focused documentation checks passed after link repairs. Docker execution and remote installation remain unverified.
**Isolate test workflows from installed plugin settings** - COMPLETE. Cleared inherited workflow settings in the shared test fixture so source tests use their temporary projects. Native plugin tests still set their own package. The full suite passed 10,119 tests with four skips and 92.18% coverage under a native launcher.

## 2026-12-28

- **Protect workflow file rollback from conflicting edits** - COMPLETE. Added a read-only preview and journaled rollback for verified workflow writes. Git conflicts and unowned edits stop restoration. Covered interrupted creation and access-time changes in review. The full gate passed with 91.81% global and 98.19% changed-line coverage.
- **Verify Cortex plugin packages against the running server** - COMPLETE. Added a reusable package verifier and CLI. Generated Codex and Claude stdio servers matched the expected wheel build and workflow contracts in disposable settings. The full gate passed with 91.84% global and 97.94% changed-line coverage.
- **Update Cortex automatically from Git main** - COMPLETE. Added managed POSIX launchers for both hosts, guarded Git fast-forwards, verification, fallback, pause and status. Scripted Git and real stdio tests used three distinct wheel builds and verified cleanup before fallback. No live enrollment. Coverage was 98.41% on changes and 91.91% overall.
- **Track loaded workflow dependencies across resume** - COMPLETE. Bound workflow recovery to actual entry points, scoped sources and host-reported late dependencies. Real restart checks preserved history and rejected changed or unavailable inputs. Both hosts accepted supported older launchers. Full gate coverage was 99.59% for changes and 91.93% overall.
- **Enforce test process deadlines during streaming output** - COMPLETE. Applied one monotonic test deadline to discovery, reads and exit. Cancellation targets the launcher and retains workspace ownership when teardown is uncertain. Full and selected Python and SwiftPM controls passed, with 99.51% coverage for changes and 92.00% overall.
- **Guard Cortex output and progress boundaries** - COMPLETE. Kept diagnostics off MCP stdout, shared typed workflow and quality events with CLI logging, and isolated optional delivery failures. A real stdio test verified reconnect and durable decisions. Full gate passed with 9,939 tests, four skipped, 92.03% overall and 114 of 114 measured changed lines covered.
- **Verify authority for durable operator decision requests** - COMPLETE. Added durable operator and system reviews through pipeline_handoff. Protected host attestations and exact review evidence are rechecked before single use. Refresh, revision, redaction and restart passed 53 new cases. Full gate passed 9,992 tests with four skipped, 92.07% overall and 392 of 392 measured changed lines covered.

## 2026-12-27

- **Verify the running Cortex MCP build and workflow capabilities** - COMPLETE. The health resource and diagnostic expose the loaded package build and a versioned capability fingerprint. The Python workflow client and plan execution CLI check required operations, contracts and pins before writes. Legacy or incomplete evidence fails closed for the requested action. Full Cortex checks passed, with 91.76% overall coverage and 183 of 183 changed source statements covered. A fresh local stdio session verified compatible startup.
- **Measure dependency-aware test selection without skipping final tests** - COMPLETE. Three historical change sets reached all 9,668 test IDs on the current arm64 checkout. Each fresh full run passed 9,664 tests with four unchanged conditional skips. The controls detected an omitted failure. Keep the current gate. See the [trial report](../analyses/analysis-cortex-dependency-selection-trial-2026-12-27.md).
- **Check Cortex recovery across combined workflow failures** - COMPLETE. The [recovery study](../analyses/analysis-cortex-workflow-recovery-study-2026-12-27.md) compared 129 transitions in 44 states. It detected three injected faults and found no genuine difference within the bound. Keep the study optional.

## 2026-12-25

- <!-- memory_type: status -->
- <!-- memory_type: status -->
- <!-- memory_type: status -->
- **Enforce typed workflow phase contracts** - COMPLETE. Validated phase inputs, results and resume outcomes against 28 built-in contracts. Checked skill-pack bindings before dispatch, removed arbitrary predicate evaluation and verified compatibility with exact receipt replay.
- **Execute workflow scenarios with deterministic stubs** - COMPLETE. Executed Do, Commit and Fix with deterministic call and artifact checks. Blocked selection now stops before implementation. A second MCP process recovered interrupted finalization without repeating completed work. All 199 selected checks and 9,472 full-suite tests passed.
- <!-- memory_type: status -->
- **Bind pipeline resume to workflow identity** - COMPLETE. Verified exact workflow recovery with two real MCP restarts, original attempts and deadlines, source and selection checks, passive inspection, and separately authorized fresh runs. All eight criteria and 9,509 tests passed.
- **Preview Do and Commit decisions** - COMPLETE. Added passive Do and Commit previews with plan selection, acceptance conditions, staged scope, ordered checks and explicit runtime unknowns. Verified both public requests preserve project state and the Git index. All four criteria and 9,531 tests passed.
- **Show read-only pipeline run timelines** - COMPLETE. Added passive run timelines, bounded live event reads and correlated tool activity. Confirmed all nine criteria, including history after cleanup, with 9,566 passing tests.
- <!-- memory_type: status -->
- **Diagnose Cortex environment readiness** - COMPLETE. Added passive Cortex and Synapse compatibility, workflow capabilities, adapter, executable and timeout diagnostics. Verified unchanged health fields and 14 tools, a bounded redacted response and no workspace changes. All four criteria and 9,608 tests passed.
- **Document Cortex workflows with reproducible demos** - COMPLETE. Linked thirteen workflow examples from the README and checked their results in two isolated runs. Verified recovery choices, Swift test decisions and rejection of incorrect documentation. All six criteria and 9,615 tests passed.
**Diagnose Cortex environment readiness** - PARTIAL. Added passive readiness reporting for Cortex and Synapse versions, live tool and phase availability, active adapter, executable permissions and timeout sources. Fresh stdio confirmed unchanged files and 14 tools. Two empty-workspace tests timed out during ancestor scans. Fix the scans, verify the full suite and review all four criteria.
**Bind pipeline resume to workflow identity** - PARTIAL. Implemented versioned run identity, attempt and decision evidence, passive inspection, guarded resume and authorized fresh runs. Recovery scenarios including two real restarts passed. The full gate timed out on four memory query tests. Confirm the full gate, review all eight criteria and finalize.
**Enforce typed workflow phase contracts** - PARTIAL. Validated handoff evidence, separated tasks and configuration, exposed contract guidance and preserved replay. All 381 selected tests passed. The third focused gate flagged one overlong fixture. Step 3 still requires skill-pack binding and predicate validation.
**Repair existing links to archived plans** - COMPLETE. Added preview, guarded apply and tests for missing and ambiguous destinations, conflicts and repeat runs.
**Maintain Markdown links during plan archival and restore** - COMPLETE. Verified bidirectional links, rollback, safe retries and preserved acceptance checks with 407 selected tests.

## 2026-12-04

- **Keep Cortex Commit running through authorized phases** - COMPLETE. Verified normal commit, reattachment, repaired-candidate retry, and staged-tree refusal in disposable repositories. Live Codex Desktop slash invocation was outside fixture verification.

## 2026-12-03

- **Keep Cortex runtime state local and retire the operations log** - COMPLETE. Verified SQLite recovery, Swift and Python startup, scoped cleanup, Git fast-forward, and the native ordered commit in temporary fixtures.

## 2026-12-01

- **Enforce descriptive names in Cortex quality gates** - COMPLETE. Cortex now requires names that describe their domain role. The shared quality worker rejects recognized tracking prefixes in new Swift or Python declarations and filenames, with exact sourced exceptions for legitimate names. Native Do and staged Commit fixture probes rejected both TW05 examples and the filename. The full M1 gate passed 9,133 tests with four skipped and 92.26% coverage.
- **Enforce plan acceptance criteria** - COMPLETE. Versioned Cortex plans require checkable mandatory criteria before readiness and passing results with linked evidence before completion. Native MCP probes verified the 94.4% refusal, 95% retry, alternate completion routes and legacy compatibility. The fresh M1 gate passed 9,158 tests with four skipped and 92.17% coverage.
- **Run commit SwiftPM tests once on the final staged tree** - COMPLETE. The optional staged-final SwiftPM path runs the full suite after the mandatory guards on the prepared Git tree. The public gate regression confirms one worker launch, same-tree verification and single-use authorization for both staged modes. Cortex gate da0f3911eff4 passed 9,160 tests with four skipped and 92.17% coverage. TradeWing activation remains outside this plan.
- <!-- memory_type: status -->
- <!-- memory_type: status -->
- **Preserve single Cortex commit verification across client disconnects** - COMPLETE. The native worker now owns ordered verification and guarded local commit creation. The focused Cortex gate passed all reconnect, rejection, and candidate checks.
**TradeWing scoped data root and reader adapters** - PARTIAL. Documented the separately pinned sibling-root boundary, exact v5 reader and v6 preparation contracts, and a fixture-only smoke and rollback. Seven synthetic containment and descriptor cases passed with repository type checks and Markdown in Cortex gate 3f5f50aa82db. Remaining work depends on the live target chat MCP identity and the preparation owner's approved isolation for v6 and its audit inputs. Docs: docs/guides/tradewing-scoped-adapters.md.
**Project Access bootstrap and owned quality runs** - PARTIAL. Updated the Cortex 1.2.0 changelog and verified a local source distribution and wheel. Release acceptance still requires real package and plugin startup on the exact candidate revision in an executor with network access, followed by maintainer review.

## 2026-11-30

- **Restart ordered Cortex Commit checks** - COMPLETE. Both public Commit paths prepare the exact candidate, run cheapest checks first, restart after effective repair, and validate the final tree before a local commit. The shared Markdown gate avoids building and testing. Native quality passed with 9,104 tests, four skipped and 92.20% coverage. Production commit and push were not exercised.
- **Restart scoped Cortex Fix checks** - COMPLETE. Public native and executable Fix use ordered, bounded repair and restart. Real docs scope ran rumdl and docs without source checks or tests. Native full scope ran 12 stages, passed 9,070 tests with four skipped, and measured 92.20% against 90%. No Git writes or publication occurred.
- **Archive and restore Deferred plans** - COMPLETE. Verified public archive, restore, listing and Do selection with approval-bound rollback checks, 219 focused tests and a native full gate.
- <!-- memory_type: status -->
- **Archive and restore Reference plans** - COMPLETE. The exact-fixture-exclusion serial verification passed 9,088 tests with four skipped and 91.99% coverage. The default Python adapter command and explicit serial override passed with the environment setting unset and inherited as zero.
- <!-- memory_type: status -->
Replaced linked Git fixtures in the canonical-read and checkpoint tests with simulated discovery responses and a separate index. All 58 focused tests passed in the main checkout.
**Archive and restore Reference plans** - PARTIAL. Enabled Reference through the shared reversible lifecycle. Nine focused regressions, native stdio and docs passed. The guarded broad run passed 9,059 tests, skipped four and hit 12 existing per-test timeouts. The same 12 passed separately at their original limits. Broad verification remains open.

## 2026-11-29

- **Require operator approval for persistent plan blocks** - COMPLETE. Protected manual holds with administrator policy, reconciled dependency status with the roadmap, and continued Do after run-local skips. Verified native and stdio MCP Do paths. Full quality gate passed with 9,130 tests, four skipped, and 92.14% coverage.
- **Report timings from quality logs** - COMPLETE. Verified the existing read-only CLI on fresh controller events from real Cortex MCP calls and a retained Swift/XCTest transcript. Repeated checkpoint wall times and individual durations stayed distinct. Both focused regressions passed, and input hashes were unchanged.
- **Recover completed quality receipts after MCP reconnect** - COMPLETE. Excluded rotating Cortex lease and telemetry metadata from Swift test fingerprints while preserving separate ownership checks. Verified same-run receipt adoption and source-drift invalidation across actual stdio server restarts with a synthetic Swift driver. Full Cortex gate passed with 9,131 tests, four skipped, and 92.15% coverage.

## 2026-11-28

- **Guard the active Cortex plan block transition** - COMPLETE. Quality gate b04fa76797ca passed 221 selected tests. The canonical TradeWing plan graph confirmed all four corrected statuses.
- <!-- memory_type: status -->
**Verify guarded plan blocking and dependency resync** - COMPLETE. Restored dependency unblocking when completion omits the archive filename. The full Cortex quality gate passed with 9,142 tests, four skipped, and 92.14% coverage. Applicable CI parity checks passed.

## 2026-11-26

- <!-- memory_type: status -->
- <!-- memory_type: status -->
**Reuse verified SwiftPM final tests** - COMPLETE. Standard commits reuse qualifying test evidence by default and support an explicit opt-out. A local opt-in caches SHA-256 for regular-file symlink targets, with fresh tests for uncertain inputs. The staged-commit Git hook starts without loading the tool registry and still rejects index drift. Phase A and CI parity passed with 9,123 tests and 92.11% coverage.
**Archive cancelled plans** - COMPLETE. Added recoverable archival with a distinct cancellation status, preserved historical references and dependency edges, and verified the MCP operation and 9,096 passing tests.

## 2026-11-25

- <!-- memory_type: status -->
**Verify delayed SwiftPM runner teardown** - COMPLETE. SwiftPM timeout handling now uses the remaining cancellation window to confirm teardown when a runner outlives the launcher in a separate process group. Regression coverage verifies recovery after delayed exit and continued lease retention for escaped runners. Phase A and CI parity passed with 9,076 tests and 92.06% coverage.

## 2026-11-24

- <!-- memory_type: status -->
- <!-- memory_type: status -->
- <!-- memory_type: status -->
**Stabilize quality gate regression fixtures** - COMPLETE. The SwiftPM teardown fixture waits for runner readiness and checks kernel identities for the processes it owns. The cached-result case uses a separate wait budget. The recovery tests now have their own module. Phase A and CI parity passed with 9,075 tests and 92.07% coverage.
**Verify SwiftPM timeout teardown** - COMPLETE. On macOS, Cortex requests SwiftPM cancellation, reaps the launcher, and verifies descendant completion before publishing an exact-attempt completion receipt. The timed-out gate still fails. Regression cases retain the lease for live, escaped, and unverifiable descendants. A native XCTest timed out and the next detached gate passed. The full Cortex gate passed with 9,075 tests, four skipped, and 92.07% coverage.
**Recover confirmed quality-worker leases** - COMPLETE. Cortex can reclaim a running lease after an interrupted exit when its exact attempt has a completion receipt and the process group is gone. Uncertain descendant completion retains ownership. Added eight regression cases. The full gate passed on retry with 9,064 tests, four skipped, and 92.18% coverage.

## 2026-11-22

- <!-- memory_type: status -->
**Fix the public cortex-do entry point** - COMPLETE. The project Codex skill now opens the public Synapse loop prompt. Phase A passed with 9,056 tests and 92.18% coverage.

## 2026-11-21

- <!-- memory_type: status -->
- **Migrate Cortex to FastMCP 4 and MCP SDK 2** - COMPLETE. Added regression coverage for both MCP protocol eras across stdio root discovery and the HTTP bridge. Synced the local environment from `uv.lock` and retained the approved rumdl version and compatible Black, Ruff, and Pyright pins. Phase A passed with 9,040 tests and 92.16% coverage.
- **Reuse verified Swift tests in the standard commit workflow** - COMPLETE. A native macOS fixture recorded one passing Phase A test with measured coverage, zero final executions after a declared documentation change, a blocking Markdown error, and a fresh suite after a Swift edit. The full Cortex quality gate passed with zero errors and warnings.
- **Expose Cortex workflows as project Codex skills** - COMPLETE. Added the cortex-plan, cortex-do, and cortex-commit project skills. Each forwards to its canonical Synapse prompt through the configured Cortex MCP. Codex discovered all three from the Cortex checkout. Verified the links and passed Cortex Phase A and CI parity.

## 2026-11-20

- **Aggregate Swift runner summaries and reject incomplete test runs** - COMPLETE. Aggregated independent Swift Testing and XCTest summaries; explicit failures and incomplete runners remain red. Kept only the documented SIGBUS teardown case and reported known issues separately. Cortex focused job 7bc0d0b00328 passed 96 tests; two existing logs replayed at 8 and 11,121 tests.
- <!-- memory_type: status -->
**Verify local Cortex staged-final Swift and runner diagnostics** - The opt-in staged-final adapter, worker identity and Swift summary fixes are validated locally. Default behavior remains off. A full local TradeWing pilot passed Swift and parity but did not complete its second same-owner check before the timestamp correction; the corrected real-project acceptance remains open.

## 2026-11-18

- <!-- memory_type: status -->
- <!-- memory_type: status -->
Early Markdown failure in full Swift gates: Native Swift fixtures verified successful full tests, earlier rejection for broken Markdown or missing approved rumdl, and final rejection when tests introduce a Markdown failure.
SwiftPM final-gate test evidence: Native M1 confirmed a full fresh final gate reused the one measured Swift test after an explicitly declared documentation-only change. Deployment requires the matching Synapse caller and an explicit project opt-in.

## 2026-11-17

- <!-- memory_type: status -->
- <!-- memory_type: status -->
- **Quality worker cleanup and final gate timeout** - COMPLETE. Reap finished workers before checking ownership and inherit the project timeout in Step 12. Phase A passed with 8,963 tests and 92.24% coverage.
- **SwiftLint commit gate** - COMPLETE. Added strict lint and baseline-free error checks for opted-in Swift projects, with regression coverage for the final gate.
- **Idle quality worker cleanup** - COMPLETE. Reap exited detached quality workers while the owner is idle so another server can acquire the lease.
**Swift Testing summary parsing** - COMPLETE. Parse the result from the runner summary line so status words in test names do not affect the run status or coverage. Added regression tests; the Cortex quality gate and applicable CI parity checks passed.

## 2026-11-16

- <!-- memory_type: status -->
- <!-- memory_type: problem -->
- <!-- memory_type: status -->
- <!-- memory_type: status -->
- <!-- memory_type: status -->
- <!-- memory_type: status -->
- <!-- memory_type: status -->
- <!-- memory_type: status -->
Delegate project discovery and exclusions to SwiftFormat. Call SwiftFormat once from the project root in its native directory mode. Preserve the version pin and the separate Apple formatter behavior.
Repair retired guide reference. Link to the historical source revision of the retired guide instead of a removed local path. Both GitHub Markdown checks and the full Cortex gate passed.
Retire optional Project Access operations. Remove the dedicated access feature without replacing it or changing host or workflow security. Full Cortex gate passed.
Use a safe import path for synthetic workers. Prevent the helper named types from shadowing Python standard library modules in Linux fixture processes. All ownership tests passed on Linux.
Honor busy responses in public quality smoke. Keep real pass and fail assertions while waiting for the workspace lease; require stable ownership for every exposed job handle.
Pinned available rumdl 0.1.96, encoded local wheel paths, corrected Markdown, and required the real Codex startup smoke in CI.
PARTIAL - One authorized verbose packaged retry13e8c975f82d failed again:1run/0passed/1failed/0skipped,pytest1,UVexitnotexposed. Safe retained stderr proves pypi.org simple-index metadata request for fastmcp during dependency resolution before Cortex Initialize, then DNS lookup failure after3 internal retries3.2s. Security synthetics336a6fd61885:23/23passed; final actual seven non-test checks plus Markdown green. No further real/plugin/full/DNS attempt or publication. Bounded sanitized JSON retained; same uv/uvx0.13.8 and unchanged guard. Normal authorized DNS/HTTPS remains prerequisite.
PARTIAL - Repository uv launch contract and controlled test state implemented; existing A/B/C preserved. Contract 003582c4b59d and final unit/static e8c6b1827929 passed eight checks plus Markdown, zero errors/warnings. Real f9e5b4ab269d: 32 run, 31 passed, one DNS failure before Cortex Initialize, zero skipped; actual owned cache/tools and uv0.13.8 proven. Real plugin/wheel/startup, full gate and Step12.7 remain unverified. No real retry, commit or push. Separate approved standalone uv/uvx update0.7.9 to0.13.8 succeeded without PATH/permission changes. Remaining prerequisite: authorized DNS/network for the genuine dependency fetch; hostname/dependency redacted and unknown.

## 2026-11-15

- <!-- memory_type: status -->
- **Cache-independent approved Markdown tool** - COMPLETE. Scope C draft uses approved pinned installed rumdl without shared uv cache or interpreter fallback. Native selected proof: 45 passed, 0 failed; final all-checks and Markdown gate green; coverage unmeasured. A/B remains BLOCKED with three permission-denied lifecycle cases. No install, commit, activation or publication.
- <!-- memory_type: problem -->
**Owned quality lifecycle, session and packaged diagnostics** - PARTIAL. Cooperative lifecycle and genuine owned-session fixtures are verified by scoped Cortex gates. Packaged diagnostics now prove the unchanged uvx refresh fails to open the previously prohibited cache .git target with errno 1 (receipt b6a74bed1d02: 9 selected, 8 passed, 1 failed, 0 skipped). Seven synthetic diagnostics and editable protocol pass. No retry or workaround followed. Full final gate, Step 12.7 and publication remain BLOCKED; original checkout preserved.
PARTIAL: Separate A/B bootstrap and owned-quality-run draft is implemented in isolated worktree; last native selection121 passed of124, with3 PermissionError lifecycle cases. No denied action was retried;14 later mocked uncertainty cases remain unexecuted. Scope C independently restored the official gate and is verified; original adapter draft untouched.

## 2026-11-14

- **Approved project access** - COMPLETE. Opt-in files, SQLite snapshots and approved jobs validated; fresh full gate and 58 fixture cases passed. TradeWing activation requires an approved policy and server restart.
- <!-- memory_type: status -->
**TradeWing connection plan** - COMPLETE. Verified the target chat, known paths and existing partial-archive command through read-only history. Documented concrete integration blockers, fixture-only approval and rollback; scoped adapter work remains PENDING in its registered plan.

## 2026-11-12

- <!-- memory_type: milestone -->
Completed Git LFS status, local setup, and pattern tracking via Cortex MCP session(). Focused quality gate passed, including Git LFS, checkpoint, and tool inventory tests. Live stdio smoke passed against Git LFS 3.8.1 in a disposable repository.

## 2026-11-10

- <!-- memory_type: status -->
- <!-- memory_type: status -->
- <!-- memory_type: milestone -->
- <!-- memory_type: milestone -->
- <!-- memory_type: status -->
- <!-- memory_type: status -->
Expanded provenance validation passed 106 focused tests, including overnight UTC ranges, punctuation boundaries, malformed offsets and invalid endpoint times. Historical records remain unchanged.
Validated explicit UTC provenance time ranges without reinterpreting malformed ISO offsets. Both endpoints must be calendar-valid and may span midnight; work-entry metadata remains strict. Expanded scoped regression gate passed all 66 tests with zero errors or warnings.
Completed precise provenance timestamp validation with strict work-entry metadata, calendar-valid full-token checks, and unit-aware numeric grids. Updated public contract and synthetic regressions; scoped quality gate passed 57 tests with zero failures or skips. Historical project records were not rewritten.
Completed selected Swift build timeout budget: BUILD_TIMEOUT overrides the configured gate budget, with a bounded 300-second fallback; invalid values and real timeouts fail closed. Ordinary adapter semantics remain unchanged. Scoped regression gate passed 121 tests, with CI parity green and Synapse unchanged at 43d1d387.
**Tracked submodule checkpoint preservation** - COMPLETE. Checkpoints now capture tracked submodule targets while preserving separate staged and unstaged states and excluding submodule contents. Real MCP checkpoint verified unchanged index and worktree hashes. Selected quality gate passed 93 tests; full suite was not run. Updated Synapse to published 43d1d387 for JIT Metal resource packaging.
**Project-selected Swift formatter** - COMPLETE. Unified formatter selection and exact SwiftFormat version enforcement across checks and autofix. Preserved default SwiftPM and Xcode formatter choices, removed silent missing-tool success, and retained explicit owned-file scope. Selected quality gate passed all 76 tests; full suite was not run.

## 2026-11-09

- <!-- memory_type: status -->
- <!-- memory_type: status -->
- **Quality-gate project budget and selected-test checks** - COMPLETE. Changeset ships persistent project test budgets (.cortex/config/quality-gate.json, DEFAULT_TEST_TIMEOUT 900s, fail-closed validation, configure_quality_gate pipeline_handoff operation) and explicit selected-test quality gates (test_filter task key with one-argv-element pytest -k / SwiftPM --filter execution, non-mutating selected_source_checks, scoped receipts carrying test_scope/coverage_scope/full_suite_validated=false, separate job identity per filter). /cortex/fix remediation brought the tree green: three over-length functions extracted, swift_adapter.py reduced below the 400-line cap via extract_swift_test_counts relocation to swift_test_diagnostics.py, two over-length tests refactored with patch-scaffolding helpers, PipelineDirtyTracker imported from its defining module. Full run_quality_gate green (0 errors, 8743 tests, coverage 0.9211 >= 0.90), docs gate green, parity Pass1/Pass2 green, Pass3 skipped (no DocC step in CI).
**FPF practices in implementation review, scoped context, and shaping** - COMPLETE. Implementation review verifies the initiating request and plan against observed evidence. Scoped context distinguishes current project rules, the selected plan, history, and evidence. Shaping records preserve observable triggers for revisiting dependent decisions. Fresh Cortex quality gate and scoped MCP smoke passed.

## 2026-11-02

- <!-- memory_type: milestone -->
- **Session checkpoint operation and CI-blocking gate remediation** - COMPLETE. session(operation="checkpoint") implemented and wired into commit preflight (dispatcher, start_tools env kwarg, git_checkpoint module, 273-line test suite, API docs, submodule prompts); Swift spelling-checker pyright/spelling defects fixed in Synapse; full gate green (0 errors, coverage 92.05% >= 90%), slow suite 18/18, CI run #824 root-caused to the pre-fix commit; changes published through the commit pipeline.

## 2026-10-28

- <!-- memory_type: status -->
- <!-- memory_type: status -->
- **Canonical-read test-helper typing correction** - COMPLETE. Suppression-free TypedDict/Unpack helper edits ship through the 2026-10-28 commit pipeline as a separate scoped commit; original feature commit 813d42eb is already pushed. Focused Pyright clean, 41 canonical regressions and direct helper smoke were verified earlier; the blocking false-green spelling gate was resolved by the wrapper repair plus full lexical adjudication.
- **Spelling verdict maintenance ship** - COMPLETE. Delegated fix-quality pass adjudicated the full honest-gate spelling backlog (2061 findings, 333 distinct tokens): 275 root-dictionary words added, 19 inert ignoreWords, 2 line-scoped fixture directives, 1 source wording fix (lossier -> more lossy); mispellled/mispellledwordzz remain flaggable and the e2e real-checker finding assertions pass twice. Root check_spelling.py exits 0 across 1526 files. Confirmation quality gate green (coverage 92.03% measured on the pre-fix full run; passing gate trims the field), CI parity Pass1/Pass2 zero failures, Pass3 skipped (no DocC step in CI). Scoped commits ship spelling-verdict maintenance, canonical-read test-helper typing, and readiness-publication isolation separately. pipeline_handoff phase-result files initially persisted empty-request defaults; explicit data-argument republication verified field-complete on disk.
- <!-- memory_type: problem -->
2026-10-28: Deviation record (metadata-only). Authorized minimal fix in this repo — add .preservation/ to _ALL_MARKDOWN_EXCLUDE_PREFIXES in src/cortex/tools/files/markdown_lint_core.py plus regression test tests/unit/test_markdown_lint_preservation_exclude.py (36 focused tests passed; ruff/black clean) — was edited BEFORE cortex://context and cortex://rules were loaded. The required context/rules-before-edit order was violated; they were loaded afterwards through a process-local Cortex-bound server and the diff was re-checked against them post-hoc. The post-edit load does not restore the original order. Fix motivation: TradeWing pre-commit worker markdown stage failed with execve E2BIG after owner relocation of gitignored research archives into the repository .preservation tree. No commit or push of this repo is included.

## 2026-10-25

- <!-- memory_type: problem -->
- **Canonical-read test-helper typing correction** - PARTIAL. Original feature commit 813d42eb is pushed. Replaced two prohibited type-ignore helpers with TypedDict/Unpack in the working tree; focused Pyright reports zero errors/warnings, 41 canonical regressions and a real-worktree helper smoke pass. Follow-up commit is blocked: the spelling wrapper masks operational errors, its --files-only flag is unsupported, and a compatible direct scan found 1773 issues across 444 files. Registered repair-false-green-spelling-subprocess-verdicts as an ASAP blocker; no Synapse/source fix, job interruption, broad dictionary change, or follow-up commit was performed.
- **Repair false-green spelling subprocess verdicts** - COMPLETE. Shared spelling gate now preserves real checker failures, uses deterministic installed cspell 8.6.1 and supported lint invocation, and bounds checker-owned subprocess groups. Added80 cases; focused68 pass; changed CLI97.18% and backend100% coverage; real installed-tool and public consumer fault/success smoke exercised. Existing dictionary backlog and unchanged public success assertion remain honestly failing, outside bulk-cleanup scope. Review no_gaps; Finalize complete before final Fix gates. No commit or push.

## 2026-10-24

- **Canonical read access to approved plans across worktrees** - COMPLETE. plan()/manage_file() source=canonical reads verified canonical main plans, memory-bank conclusions and closed artifact reports with exact-byte provenance and local freshness; all writes stay local; fail-closed guards cover invalid/duplicate/bare/cross-repo mappings, symlink indirection, traversal and mid-read mutation. 41 focused regressions; quality gate 8/8, 8577/8577 tests, 92.03% coverage; docs gate green.

## 2026-10-21

- <!-- memory_type: problem -->
- <!-- memory_type: problem -->
- <!-- memory_type: problem -->
- <!-- memory_type: problem -->
- **Close ExperienceStoreCore SQLite connections deterministically** - COMPLETE. Central transaction-preserving deterministic close plus five real SQLite regressions; synthetic 20-session five-scan descriptors stayed 6 without GC. Fresh governed full gate: 8282 passed, 0 failed, 4 skipped, 91.9% global coverage; static checks, Markdown and Docs Phase B passed. Inline review no_gaps. Source-only; not deployed.
- **Repair canonical plan registration identity and consistency** - COMPLETE. Canonical live-row identity and fence-aware section/insertion boundaries preserve narrative, custom sections, history and typographic separators; lifecycle precedence, noncomplete guard, original-preimage locking and guarded rollback retained. Sixteen fence cases plus policy-refusal preservation passed. Fresh full governed gate8283passed0failed4skipped,91.9%global and95.45%changed-registration executable coverage; Docs gate passed; inline review no_gaps. Approved SQLite lifetime correction removed the prior verification blocker. Source-only, not committed or deployed; shared MCP not restarted.
- **Verify uncertain pipeline phase-result writes before retry** - COMPLETE. Existing phase-result publication now returns typed run/request/result receipts and supports read-only exact/missing/uncertain/conflicting verification plus fail-closed replay. Exact replay preserves bytes, timestamps, history and experience; separated config participates in identity. Original-envelope routing and inherited live foreign-only ownership refuse unsafe access. Added88 deterministic cases; fresh governed source gate8371passed0failed4skipped,91.94%global,100%changed(206/206); isolated real API smoke and inline no_gaps review passed. Source-only, uncommitted and undeployed; accepted registration/SQLite and foreign work preserved.
- **Revision-bound plan-scoped context packets** - COMPLETE. Typed exact-byte selected-input provenance, compact task evidence and revision-aware existing cache implemented with explicit conflicts/missingness and incoherent-snapshot refusal. Added58 cases; fresh governed gate8429passed0failed4skipped,92.03%global,98.73%changed(544/551); disposable source API smoke and inline no_gaps review passed. Existing stores, required budgets, accepted/foreign work preserved; source-only, no rollout.
- <!-- memory_type: milestone -->
- **Guard missing phase-result replay preconditions** - COMPLETE. Missing phase-result verification/replay now validates existing manifest run/pipeline and conflicting overlapping canonical typed separated configuration before allowing MISSING. Legitimate absent/initialized/compatible/new-key publication and exact byte-idempotent replay remain valid; complete/partial evidence and ownership/locking unchanged. Eight failing-before public API regressions retained with unchanged production SHA;34 new cases,323 focused assertions pass. Fresh governed full gate PID62902 passed8463tests0failures4skips,92.03%global,9/9(100%)corrective executable coverage; all format/lint/structural/type/Markdown, smoke, compile/import, LSP, Docs Phase B and inline no_gaps review pass. Preserved original archived phase-result identity/completion/history with appended actual corrective source reacceptance; all51 nonowned baseline artifacts and prior shared docs preserved. Source-only, uncommitted/undeployed; shared MCP not restarted; typed refusal untouched and remains parent-held.
- **Typed refusal outcomes for existing guarded operations** - COMPLETE. Implemented finite STALE_BASE and POLICY_BLOCKED outcomes at existing guarded Markdown and execution-owner refusal branches, with observed raw revision/target and accurate post-replacement mutation evidence; DECISION_REQUIRED excluded because no existing decision boundary exists. Narrow CLI consumes exact codes and fails closed on uncertain responses without retry. All original guards preserved; roadmap task-lock refusal now matches preview/apply. Added73 isolated cases;327 focused assertions pass, real disposable CLI preview/apply/stale/readback-noop/policy and source API smoke pass. Accepted full gate PID57031:8536passed0failed4skipped,92.05%global; changed backend129/135(95.56%), CLI27/27(100%), combined156/162(96.30%). Inline no_gaps, compile/import and final LSP pass. Preserved prior accepted/foreign work. Source-only, uncommitted/undeployed; shared MCP not restarted.
**Guard missing phase-result replay preconditions** - PARTIAL. Authorized linked corrective plan `guard-missing-phase-result-replay-preconditions` is registered once; implementation has not started. Prior no_gaps acceptance of archived verify-uncertain-pipeline-phase-result-writes is retracted for missing-phase replay bypassing existing manifest identity/config guards; historical completion/gate observations remain intact. Corrective reacceptance is pending failing-before public API regressions, minimal fix, focused/full governed checks, review and Finalize. Archived DONE metadata preserved; no invented reopen, duplicate identity or artificial dependency. Typed-refusal implementation remains held until this closes.
**Canonical registration repair verification checkpoint** - Candidate implemented, not accepted or deployed. Final owned source fingerprint `62545aad471834928af89b8ca0bfc31a956c648d32ea433dd558896105238cff`; inline owned diff review complete. Exclusive same-section fence matrix 16/16 passed (including eight nested-heading cases); scoped coverage remains 34.39% against unchanged 90% whole-source threshold. Final governed quality/lint/format/types/spelling/Markdown stages passed; Cortex Docs Phase B passed. Full acceptance is blocked by independently existing ExperienceStoreCore SQLite connection lifetime: identical bounded 20-session scan on HEAD and working sources grows FDs 59 to 145, still 145 after GC; actual workspace create-only trace opens 6186 SQLite connections. Separate approval scope is deterministic connection close preserving transactions, bounded repeated-scan regression, then full gate; no broad rerun toward exhaustion. Three future plans remain PENDING with artificial repair edges removed, one canonical row each; no feature implementation authorized. Synapse checkout/index remain 5465812ed47fde7628f285ff7943d3c390fe495a, only that gitlink staged. Coordinator-verified TradeWing cleanup remains complete; no TradeWing action, restart, rollout, commit or push by this session.
BLOCKED acceptance correction for repair-canonical-plan-registration-consistency: a read-only pure registration probe confirmed find_insertion_line_for_section counts fenced example bullets directly under Pending. With no intervening heading and no existing live canonical row, the new registration is inserted inside the fence (observed line 5). No workspace data was mutated by the probe. This remaining source defect supersedes the earlier no-findings review for insertion placement; no further source edits or test-suite retries were performed under the latest instruction to finish only plan readback/compound/reporting. The existing blocked repair plan now explicitly requires the fence-aware insertion correction and deterministic same-section backtick/tilde, first/last placement, preserved-example and byte-idempotent replay regression before acceptance. Guarded preview/apply preserved frontmatter/status/ownership, and readback plus graph verified all four actual canonical registrations remain unique and BLOCKED, with unchanged dependencies, no cycles or ambiguous IDs. Coordinator-verified live duplicate cleanup remains complete. Source rollout and full quality acceptance remain pending.
**Coordinator-verified live duplicate cleanup** - COMPLETE. The existing separate TradeWing planning MCP connection used guarded patch_document dry-run then apply with the same raw base, deleting only original roadmap line 90 (redundant diagnostic PENDING row; 570 bytes removed, no additions). The sole correct BLOCKED row and all other roadmap bytes were preserved; both plan files stayed byte-identical. Fresh coordinator read/graph confirmed diagnostic BLOCKED, dependency record-fleet-indicator-repair-and-corpus-acceptance IN_PROGRESS, diagnosis not ready. Roadmap SHA256 a0b102f3d1636e6fbd7db46367b4eb7950c7948bfedf52f52a2bdba2eb9f227a -> b7d8de901b11f83cc4ee6bab6fc5c6688c72aad00190b1e6525aefe1c4f31a9b. No re-register, status mutation, narrative restoration, source/data change, shared restart, publication or protected repair-session message. This Cortex session performed no TradeWing action; the operator-owned repair plan now records the receipt through guarded preview/apply and verified readback. Four Cortex plans retain one canonical row each and an unchanged blocked dependency graph, with no cycles or ambiguous IDs. Source rollout and full quality acceptance remain pending; no green gate is claimed.
BLOCKED acceptance: canonical plan registration repair implemented locally, not deployed. Global live-row identity preserves custom sections, narrative/fenced/history content and typographic separators; lifecycle rules, unfinished-plan removal guards, canonical consumer identity, original-preimage locking and guarded status-failure rollback are retained. Published MCP smoke passed in a disposable root; final review found no remaining defects; changed-module LSP had zero errors, compile/import and structural checks passed. Last two-worker checkpoints: registration 141 passed with 2 ENFILE readback failures; completion 76 passed with 1 ENFILE readback failure; roadmap/graph 250 passed and 1 skipped. Final one-worker isolation passed all 5 assertions with no ENFILE; governed whole-source coverage remained 36.82% against unchanged 90%, so no green gate is claimed. Isolated HEAD/current timing comparison showed no demonstrated regression. Full Cortex gate remains blocked by the foreign Synapse gitlink; governed formatting/lint verification lacks a safe authored-files-only route. Registered/read back repair-canonical-plan-registration-consistency (operator-owned) and three finite dependent improvement plans: verify-uncertain-pipeline-phase-result-writes, revision-bound-plan-scoped-context, typed-guarded-operation-refusal-outcomes. All four are BLOCKED, each has one canonical roadmap row; graph has no cycles/ambiguous IDs. Future features were not implemented. TradeWing duplicate cleanup remains coordinator-owned via its existing planning connection; this session performed no TradeWing action, shared restart, rollout, permission change, staging, commit or push. OMP session 01a15dc0-a550-7758-a70f-500b85986d9a.

## 2026-10-13

- <!-- memory_type: status -->
**Guarded Memory Bank entry repairs and date-signal timestamp semantics** - manage_file patch_document accepts .cortex/memory-bank/activeContext.md and progress.md for operator-approved single-line entry-prose repairs (labels, list syntax, comments, status/lifecycle markers, headings and blocks frozen; insertion/deletion/reordering and duplicate lines rejected; hash-guarded preview/apply/stale flow unchanged), with closed-target, entry-boundary and sole-root SDK protocol tests. Timestamp validator now treats slash/hyphen triplets as dates only with a calendar signal, so inventory counts (21/34/43) are not violations; docs updated (tools API, commit-pipeline phases design). Commit prompt DocC Pass 3 gained an applicability gate (runs exactly when quality.yml defines the DocC step; missing Sources with the step defined stays blocking) replacing per-commit operator waivers.

## 2026-10-11

- <!-- memory_type: preference -->
**Context occupancy exact-match session binding** - Context-usage reads now require the caller's trusted harness session_id, captured from the SessionStart hook event into the session log (set_host_session_id); read_context_usage(project_root, expected_session_id) returns data only on an exact match with a TTL-fresh snapshot, so a session that opens within a closed one's TTL never inherits its occupancy, and unbound callers always render UNAVAILABLE. The previous sole-fresh-snapshot heuristic was removed. Regression tests at store and health level; focused suites 87 passed, pyright clean.

## 2026-10-10

- <!-- memory_type: problem -->
- **Live Context Occupancy Telemetry** - COMPLETE. Statusline producer script + project-scoped context-usage store + session() context_occupancy health field (UNAVAILABLE without fresh snapshot, TTL 900s) + 80%/95% warn-only suggestions; host-captured statusline fixture pins the payload schema; 27 new tests, focused suites 57 passed, review no_gaps.
- <!-- memory_type: status -->
**Live Context Occupancy Telemetry session attribution** - Context-usage snapshots are now per-host-session files (context-usage-<sid>.json) written by the statusline producer; the reader attributes occupancy only while exactly one session_id has TTL-fresh snapshots, fails closed to UNAVAILABLE when two concurrent sessions are ambiguous, and surfaces host_session_id on the summary. Unattributable payloads (no/empty session_id) write nothing. Six isolation tests added; focused suites 63 passed, pyright clean.
**Truthful quality-gate reporting (Swift compile failures and cached gate retries)** - COMPLETE. SwiftTestStatus.COMPILE_FAILURE captures distinct compiler error lines; the Swift adapter reports zero executed/failed tests without a parsed summary and surfaces compile errors; delivered gate retries label cached_result/cached_job_id/cached_started_at/cached_completed_at while force_fresh stays unchanged. Regression tests cover compiler vs success/teardown precedence, cache provenance and fresh bypass. Real SwiftPM compile-failure temporary-package smoke (missingSmokeSymbol): zero tests, compile_failure, diagnostic preserved. Actual delivered-envelope file smoke: cached markers/times correct, original bytes unchanged. Tests split into test_swift_adapter_diagnostics.py to meet 400 logical-line parity, reusing an existing helper and explicit bytes concat. Phase A fresh gate: 8001 passed, four existing skips, 91.81% coverage after three scoped test-quality repairs; applicable file-size/function/build CI subprocesses passed; The mandatory DocC subprocess returned exit 2 because Sources does not exist. Commit 266c366b was pushed before that failure was observed due to an incorrect applicability assumption; the operator subsequently explicitly waived DocC for this commit. The subprocess itself did not pass; no rollback or additional commit was performed.

## 2026-10-09

- **Per-connection pipeline run ids for concurrent cortex pipelines** - COMPLETE. Concurrent /cortex pipelines no longer share one durable run id: each connection owns its run via the ownership registry (.cortex/.session/.pipeline-runs.json), adoption of dead-owned incomplete runs is guarded (TTL, live-owner cross-check, store incompleteness, pipeline scoping) and fail-closed under lock contention, resume never attaches or reports a live sibling's or unlatched run, and init supports explicit resume_run_id. 22 regression tests; focused suites 100 passed / 0 failed.

## 2026-10-08

- <!-- memory_type: milestone -->
Fixed sibling-session registry invisibility: split agent identity (CORTEX_SESSION_ID, per-process) from pipeline identity (CORTEX_PIPELINE_SESSION_ID + .active-session.json marker, restart-durable). Previously the pipeline resolver latched the project-global marker id into CORTEX_SESSION_ID, so every concurrent MCP server process in a project converged on one agent id: siblings overwrote each other's sessions/active.json entry, list_concurrent_sessions(exclude_current=True) hid it from everyone, and any sibling's deregister wiped the shared slot. session start now auto-registers (heartbeat upsert that preserves an explicit register's task/role) and listings hide entries stale >24h. pipeline_state and pre_commit_config resolve the pipeline id via the resolver with mint=False.

## 2026-10-07

- <!-- memory_type: problem -->
- <!-- memory_type: status -->
26-10-07-19-58 Commit verification: fresh native quality gate passed 7,940 tests with 91.75% coverage and zero reported errors/warnings. Changed-file structural/build subprocesses and full-repository size scans passed for applicable languages. The operator explicitly exempted the inapplicable Swift-only DocC subprocess after its missing Sources failure; no Swift sources or dummy gate were added. Staged wiki ingest skipped tests/README.md as unmapped and returned no errors or generated files. Active context now records the CI repair, preserved guards and real MCP behavior proof. Roadmap intentionally unchanged: this scoped repair has no pending plan.
CI repair 26-10-07-19-40: Actions run 37651579407 failed Pyright because document-patch fixture **overrides could bind typed context parameters. Made fixture inputs positional-only, preserved malformed-request coverage. Repaired downstream logical-function limits by extracting plan execution validation/locked apply and CLI parameter/payload/response handling; relocated document-patch dispatch import. Existing guards, APIs and fail-closed workflow unchanged. Exact CI suite: 7,940 passed, four skipped, 91.75% coverage. Public smoke: four passed with JUnit acceptance; real patch/dispatch and fresh stdio CLI preview/apply/stale refusal smokes passed. Black, Ruff, complete type checks, file/function limits, spelling, Markdown lint/links and full eval (10/10) passed locally; baseline comparison unavailable. Updated tests README with fixture boundary and complete structural gate scope. No commit, push or remote workflow rerun.

## 2026-10-06

- <!-- memory_type: status -->
- <!-- memory_type: milestone -->
- <!-- memory_type: status -->
- <!-- memory_type: preference -->
- <!-- memory_type: status -->
26-10-06-09-30 [MEASURED] Repaired GitHub Actions run #803 test setup: removed offline mode from the packaged artifact-migration launcher while retaining current-checkout package refresh; isolated PATH lookup in both PHP missing-toolchain tests. Production adapter fallback unchanged. CI-parity command with uv 0.12.23 passed 7,842 tests, 4 existing skips, coverage 91.72% (artifact://160). Focused PHP tests passed with discoverable ambient tools, and production PATH fallback was exercised separately. Black, Ruff, and Pyright passed for the two edited test files. No commit, push, or workflow rerun.
Verified report-reference cleanup for commit: fresh full quality gate passed 7,842 tests with 91.72% coverage and zero errors; applicable CI structural subprocesses passed. Staged wiki ingest updated two public guides and reported all six current/archived outputs, while skipping the canonical analysis and reference page to avoid recreating report-body copies.
Removed full-body wiki duplication for review/session-analysis filing: navigation pages link to exact canonical outputs, including independently colliding names. The specified post-prompt report remains byte-identical; its wiki page is a reference only. Public filing/search and Recent Artifacts/L3 smoke passed, with 72 focused tests and structural/lint/type checks green. No historical backfill, commit, or push.
Fixed staged wiki publication output completeness after the final gate exposed a stale source-text assertion against immutable migration-guide history. Stable-path ingest reports newly archived source snapshots and changed catalog paths. Removed three obsolete wording tests and added actual write-set/preserved-history regression proof. Sixty-three focused consumer tests passed; isolated actual-doc smoke verified 108 resolving catalog pages, replay nonmutation, and historical-byte preservation.
Implemented canonical report storage and guarded legacy artifact relocation across filing, metadata, search/context, snapshots, and lint. Verified preview nonmutation, 18-report apply, link rebasing, byte preservation, empty-root removal, and receipt replay in an isolated temporary workspace. Full suite: 7,842 passed, four skipped; 91.71% coverage. Resolved pre-existing Synapse formatting, unused prompt helper, and timeout-guide anchors; public gate success/failure smoke passed. Swift-only DocC gate explicitly exempted by operator for this Python project; all applicable structural subprocesses passed. Five staged source documents ingested into ten wiki pages without errors.

## 2026-09-17

- Completed analysis serialization investigation: real nested models serialize through cortex://analysis, rule inventory counts actual rules, isolated workspaces remain separate, quality/docs gates passed, and original routing was preserved.
- **Resolve quality-gate MCP transport timeout** - COMPLETE. Public gate returns resumable handles after 20 seconds; same-worker resumption, stale-cache rejection, terminal failure preservation and auto-fix exclusion verified through focused tests and real MCP calls. 8,089 tests passed; 91.60% overall coverage.
- Completed Cortex Claude/Codex plugin packaging and lifecycle hooks with user-approved best-effort deduplication; 48 focused regressions passed, actual-host evidence retained, no runtime changes for acceptance relaxation.
- Completed existing plan registration updates: in-place changes, idempotent replay, atomic failed-write preservation; 123 focused and 8,104 full-suite tests passed.
- Completed investigate-autofix-mcp-transport-timeout: bounded resumable autofix, durable finalization and error recovery, fix/quality mutual exclusion; 42 focused tests and real delayed MCP smoke passed. Evidence: .cortex/.session/autofix-transport-evidence.json.

## 2026-09-16

- **Investigate Cortex quality gate MCP transport timeout** - COMPLETE. Recovered detached outcome and verified a 900-second client timeout returns an authoritative gate result beyond 30 seconds. No transport code change or duplicate worker; remediation gate failures remain explicit.
- **Remediate Project Review Findings: Safety, Rules, Planning, Context, and Verification** - COMPLETE. All seven findings have regression evidence. Complete context accounting and bounded graph previews preserve required content; real public MCP workflows and CI smoke/slow gates verify outcomes. Fresh quality gate: 8,042 passed, four skipped, 91.56% coverage; nine public workflows and 21 slow tests passed; docs gate and inline no-gaps review passed. No commit or push.

## 2026-09-08

- <!-- memory_type: milestone -->
- PARTIAL: Project review remediation Step 2 complete — validated WAL snapshot/restore boundaries, bounded replacement recovery, atomic file restore, and structured errors; fixed reflection's indented-handler false positive. Fresh quality/reflection gates passed: 7,863 tests, four skipped, 91.48% coverage. Steps 3–9 remain pending.
- PARTIAL: Project review remediation Step 3 complete — historical reads now enforce memory-bank Markdown scope and validated WAL paths while preserving nested history/provenance. Added 46 cases; fresh quality/reflection gates passed: 7,909 tests, four skipped, 91.49% coverage. Steps 4–9 remain pending.
- PARTIAL — Project review remediation Steps 1–4 complete; Steps 5–9 remain PENDING. Step 4 restores selected shared generic/general rule delivery, preserves local overrides and nested identities, and accounts for delivered rule tokens separately from governance. Added 21 integration cases and fixed public resource text decoding. Fresh quality/reflection gates passed: 7,930 tests passed, four skipped, 91.49% coverage; live rules returned one rule totaling 702 tokens and identical consecutive reads. This invocation added 159 regression cases across Steps 2–4 and the reflection fix. Next: Step 5, recoverable and idempotent plan completion.
- PARTIAL: Completed Step 5 of project-review-remediation-2026-09-08. Plan completion now prevalidates inputs and reads, persists bounded typed recovery state, uses one cross-process lock with expected-hash atomic writes and WAL preservation, canonicalizes DONE frontmatter, and safely handles retries, interruptions, archive collisions, tampered recovery metadata, and concurrent conflicts. Added 38 focused cases; fresh Cortex quality gate passed all checks, with the final integrity batch bringing the suite to 7,967 passing cases and four skipped; last explicit coverage was 91.39%, and reflection reported 17 advisories with no errors. Steps 6–9 remain PENDING; Step 6 is next.
- PARTIAL: Project review remediation Step 6 complete. Archive-aware unique plan discovery, active-only readiness, preserved manual/custom statuses, consistent metadata and scoped context, and guarded status repair are implemented. Fresh final quality gate passed with zero errors/warnings; last detailed suite: 8,020 passed, four skipped, 91.41% coverage, followed by one test split and another green full gate. Thirteen archived statuses repaired from exact completion evidence with a retained snapshot; all repeat calls were no-ops and other content was preserved. Graph/context/session agree: one READY plan instead of 552. Steps 7–9 remain PENDING; Step 7 is next.
**Project Review Remediation: Owned-File Quality Scope** - PARTIAL. Completed Step 1 of the review remediation plan: shared validated installed-skill scope for structural checks, Markdown lint/autofix, links, CI, and local parity; source symlinks remain checked. Added 34 regression cases; forced-fresh full Cortex quality gate passed with zero errors/warnings. Installed package contents and lock metadata preserved. Steps 2–9 remain PENDING.

## 2026-09-05

- **Wire Usage-Pattern Analytics to Session Logs and Package-Relative Tool Analysis** - COMPLETE. cortex://analysis now returns real usage_patterns (projected from .cortex/.session/ load_context logs) and a non-zero tools count (package-relative tools_dir). Dead access-log.json writer and pattern_normalization module deleted; track_usage_patterns flag now has an effect. 7736 tests pass, coverage 91.4%.

## 2026-08-31

- **Falsifiable Prediction Gate and Graded Miss Ledger** - COMPLETE. Seven-form claim vocabulary, automatic grading against the next quality gate inside the existing record_gate_result hook, HIT/MISS/UNGRADED verdicts persisted as experience nodes, session(operation="predict") plus a brief predictions line, and the predict-before-you-edit doctrine rule. 66 tests added; 7727 pass at 91.42% coverage; quality and docs gates green. Review caught and fixed two grader defects: a false HIT in error-gone when the gate reports failures per check rather than per file, and a node id containing "error" reading as a test failure.

## 2026-08-30

- <!-- memory_type: status -->
- **Content-Preserving WAL for AS-OF Reconstruction** - COMPLETE. WAL entries now store zlib+base64 reverse deltas, delta_codec, and experience-store step numbers; new wal_content.py provides hash-verified as_of reconstruction plus size-bounded compaction; memory_wal gained an as_of operation for analyze-pipeline evidence. 20 new tests, quality gate green.
- **Fix archive-blind plan-graph summaries in session brief and optimization handlers** - COMPLETE. compute_artifact_graph defaults to include_archive=True; build_plan_graph_surface_bundle dropped the per-caller flag. 2 regression tests added.
- <!-- memory_type: problem -->
**Zero-Effective-Budget Fix in load_context** - COMPLETE. `calculate_effective_budget` subtracted the full 10,000-token response reserve, so any request at or below the reserve resolved to 0 and excluded every file while still returning `status: success` (source of the `token_budget=0, files_selected=0, files_excluded=7` telemetry records). Reserve is now capped at half the budget. `default_budget` lowered 80,000 -> 25,000 (15,000 effective) across `config_defaults.py`, `models/_config.py`, `config.py`, and `.cortex/config/optimization.json`, sized to the observed 12,447-token memory bank. New `tests/unit/test_effective_token_budget.py` (4 cases); two tests that had ratified the bug in their comments and three pinning the old default were corrected. Quality gate green.
**Plan Frontmatter Normalization and Roadmap-Page-Refresh Redirect Extraction** - COMPLETE. Added `PlanExecutionMode` enum and `normalize_plan_slug`/`resolve_plan_status_token` helpers in `artifact_graph.py` tolerating quoted/legacy status spellings and `depends_on` entries with a `.md` extension or directory prefix. New `plan_frontmatter_normalize.py` rewrites plan frontmatter to the canonical schema, wired into `pre_commit_fix_quality.py`'s memory-bank lint autofix. `prompts_registration.py` workflow-redirect branch extracted to `_try_workflow_redirect`.

## 2026-08-28

- <!-- memory_type: problem -->
Hoisted `progress_entry` format validation in `complete_plan` to run before any file mutation, alongside the existing `date_str` check, via a new `_reject_bad_inputs` helper in `completion.py` and `complete_plan_invalid_progress_entry_json` in `completion_ops.py` — closes a partial-completion hole where a late-raised entry-format error left the roadmap bullet removed and activeContext mutated but no progress row written and the plan not archived. Coverage 91.36%.

## 2026-08-21

- <!-- memory_type: preference -->
- **Agent Spec Honesty Guard Regression Test and implement-code Tool Grant** - COMPLETE. Added `tests/integration/test_agent_spec_honesty_guards.py` guarding Synapse `claude-agents/*.md` specs against pre-filled `"status":"passed"` handoff templates and requiring the "Never write a value you did not observe" no-fabrication rule wherever an agent writes a gate result (regression: commit Phase C previously shipped a template an agent could copy without running the check). Granted `implement-code.md` the `ReadMcpResourceTool` tool so it can read `cortex://` resources directly. Synapse submodule bumped ce89e716 -> a77cf2c4. Coverage 91.36%.

## 2026-08-18

- <!-- memory_type: status -->
- **PHP Language Keyword Detection and generic/general Rules Category Alias** - COMPLETE. Added a `php` language-keyword bucket (`php`, `laravel`, `symfony`, `composer`, `artisan`) to context detection, mirrored across `context_detector.py`, `config_defaults.py`, `_config.py` (`LanguageKeywordsModel.php`), and the generated `.cortex/config/optimization.json` / `docs/api/config-defaults.json` snapshots. `RulesLoader` gained `_resolve_category_alias` with a `_CATEGORY_ALIASES` map (`generic` <-> `general`) so a category-name mismatch between Synapse manifests (`general`) and Cortex's context detector (`generic`) no longer silently loads zero rules. New `test_detects_php_from_task_description` regression test. Coverage 91.36%.

## 2026-08-15

- <!-- memory_type: status -->
- **RulesIndexer Recursive .mdc Discovery and Rules Reindex Synapse Wiring** - COMPLETE. `find_rule_files` now uses `rglob` instead of a one-level `iterdir`+`glob` scan, and the rule-file pattern set gained `*.mdc`, so nested Synapse rules under `rules/<lang>/<name>.mdc` are discovered. Extracted a sync `build_synapse_manager(project_root, optimization_config)` helper in `factory_optimization.py` (the async `_create_synapse_manager` now delegates to it) and wired a `synapse_manager` into the rules manager construction in both `factory_optimization.py` and `container_optimization.py`. New `test_find_rule_files_nested_mdc` regression test. Coverage 91.36%.

## 2026-08-08

- **PHP Framework/Language Adapter Support** - COMPLETE. Added a PHP framework adapter (`php_adapter.py`, `php_parsing.py`) under `services/framework_adapters/`, and wired PHP detection/routing into `language_detector.py`, `language_quality_router.py`, `framework_adapters/detection.py`, `hook_templates.py`, and `core/constants.py`. New tests in `test_php_adapter.py`; existing detection/router/hook-template/pre-commit-registry tests updated. Quality gate green, coverage 91.26%.
- <!-- memory_type: status -->
- **Persistent Content-Hash Phase A Fingerprinting** - COMPLETE. Added `pre_commit_fingerprint_store.py` for cross-process, git-HEAD-keyed fingerprint persistence, and switched `compute_git_file_hash` to hash changed-file contents (not just names) via `_hash_source_contents`, closing a gap where an autofix pass rewriting content without changing the file set was silently skipped. `PipelineDirtyTracker.reset()` now takes `project_root` to also clear the persisted fingerprint. Wired through `pre_commit_tools_execute_checks.py`, `pre_commit_worker.py`, `pre_commit_zero_arg_tools.py`, and `session_goal_store.py`. New `test_pre_commit_fingerprint_store.py`; `test_commit_wf.py` updated.

## 2026-08-06

- **Agentic Tool-Selection Evaluation Harness** - COMPLETE. Agent-in-the-loop tool-selection eval mode with structurally enforced paired reporting (no accuracy figure without both negative kinds), kind/covered_by fixture taxonomy, 13 negative fixtures, optional lazily-imported anthropic extra, and live FastMCP schema exposure with explicit visibility gating. 61 new tests; quality gate clean, coverage 91.34%.
- **Prompt-Prefix Byte Stability Audit for Tool Schemas and Resources** - COMPLETE. Tool-schema payload and cortex:// resource bodies are now byte-stable across renders; last_indexed relocated from the cortex://rules body to an explicit rules diagnostics operation; determinism enforced by sorted name accessors, sort_keys on agent-visible json.dumps, and an AST sort_keys pre-commit audit; locked by cross-process PYTHONHASHSEED tool-schema tests and per-resource byte-equality tests with mutation guards. 30 tests added; quality and docs gates green.
- **Skill Pack Trigger Accuracy Benchmark and Description Tuning** - COMPLETE. Labeled 24-fixture trigger benchmark with pairing enforced in the runner (no accuracy figure without both a control and a near-miss); zero-signal fallback removed from _do_discover so a no-match query yields an empty recommendation with an explicit reason; token-level scorer with capped keyword contribution, non-stopword bigram when_to_use matching, and a recommendation floor; refactoring and quality manifests tuned. Top-1 0.9167 to 1.0, control FP 1.0 to 0.0, near-miss FP 0.2857 to 0.1429. Glossary gained "Skill pack". 28 tests added; quality and docs gates green.
- **Agent Skills Specification Interoperability Assessment** - COMPLETE. Field-by-field comparison of SkillPackManifest against the Agent Skills SKILL.md spec in both export and import directions; explicit NO-GO recorded with revisit conditions in the wiki. Documentation only, no code or schema changes.
- **Ponytail Simplification Cuts for Agentic Eval and Skill Pack Trigger Harnesses** - COMPLETE. All 14 reviewed over-engineering findings removed across the agentic eval, prompt-prefix, and skill pack trigger modules; net -180 lines with zero behavior change and identical trigger benchmark figures.
- **Delete Unreferenced Protocol Definitions in core protocols Package** - COMPLETE. Removed 14 dead Protocol classes and 5 wholly-dead protocol modules (-1739 lines in src/), pruned **init** re-exports to the 8 live protocols, dropped the drifted DependencyGraphProtocol.build_from_links, added an **all**/namespace agreement test, and synced docs/api and wiki source mirrors. Quality gate clean, 7579 tests pass at 91.38%.

## 2026-08-02

- **Shaping Interview Prompt (shape.md) Before Plan** - COMPLETE. Added shape.md prompt + shape-interviewer subagent for one-question-at-a-time requirements shaping; threaded shape_log_path through plan(create) to inject "## Shaping Constraints"; extended plan.md Step 4 into a four-route gate; added shared plan-log path validation guarding both shape and explore log paths. 17 new tests.
- **Shared Prompt Reference Layer for Synapse Prompts** - COMPLETE (negative result). Duplication measurement gated the plan: 0.19% extractable vs a 15% abort floor, so no _shared/ layer or include resolver was built. Delivered scripts/measure_prompt_duplication.py (standing measurement tool), tests/unit/test_measure_prompt_duplication.py (15 tests), and docs/design/synapse-prompt-duplication-report.md. Confirmed the REFACTORING_GUIDE/SUMMARY relocation to docs/guides/ was already done with no stale references.
- **Domain Glossary Consistency Gate in Plan Creation** - COMPLETE. Added canonical .cortex/wiki/glossary.md (30 curated terms) and an advisory-only terminology gate in plan creation covering exactly three detection cases; wired into both fast-forward and step-by-step planning modes, with a Terminology row in the /cortex/plan final report. 47 tests added; full suite 7464 passed.
- **Mechanically Enforce the TYPE_CHECKING Import Ban** - COMPLETE. Ruff TID251 banned-api in ruff.toml plus a complementary token-based source audit wired into the quality gate covering the bare `if TYPE_CHECKING:` block form and a justification-comment allowlist. Both layers verified to fire on a real violation. 16 tests, 100% coverage on new code, full suite green.

## 2026-07-23

- **Week containing 2026-07-23** - 9 entries summarized.

## 2026-07-22

- **Week containing 2026-07-22** - 3 entries summarized.

## 2026-07-21

- **Week containing 2026-07-21** - 4 entries summarized.

## 2026-07-20

- **Week containing 2026-07-20** - 12 entries summarized.

## 2026-07-19

- **Week containing 2026-07-19** - 1 entries summarized.

## 2026-06-30

- **Month containing 2026-06-30** - 2 entries summarized.

## 2026-06-25

- **Month containing 2026-06-25** - 10 entries summarized.

## 2026-06-24

- **Month containing 2026-06-24** - 5 entries summarized.

## 2026-06-23

- **Month containing 2026-06-23** - 5 entries summarized.

## 2026-05-08

- **Month containing 2026-05-08** - 4 entries summarized.

## 2026-05-04

- **Month containing 2026-05-04** - 2 entries summarized.

## 2026-05-03

- **Month containing 2026-05-03** - 5 entries summarized.

## 2026-04-29

- **Month containing 2026-04-29** - 1 entries summarized.

## 2026-04-27

- **Month containing 2026-04-27** - 2 entries summarized.

## 2026-04-26

- **Month containing 2026-04-26** - 2 entries summarized.

## 2026-04-25

- **Month containing 2026-04-25** - 2 entries summarized.

## 2026-04-24

- **Month containing 2026-04-24** - 2 entries summarized.

## 2026-04-23

- **Month containing 2026-04-23** - 3 entries summarized.

## 2026-04-22

- **Month containing 2026-04-22** - 2 entries summarized.

## 2026-04-20

- **Month containing 2026-04-20** - 5 entries summarized.

## 2026-04-21

- **Month containing 2026-04-21** - 6 entries summarized.

## 2026-04-19

- **Month containing 2026-04-19** - 3 entries summarized.

## 2026-04-18

- **Month containing 2026-04-18** - 4 entries summarized.

## 2026-04-17

- **Month containing 2026-04-17** - 6 entries summarized.

## 2026-04-16

- **Month containing 2026-04-16** - 14 entries summarized.

## 2026-04-15

- **Month containing 2026-04-15** - 11 entries summarized.

## 2026-04-14

- **Month containing 2026-04-14** - 18 entries summarized.

## 2026-04-13

- **Month containing 2026-04-13** - 6 entries summarized.

## 2026-04-12

- **Month containing 2026-04-12** - 21 entries summarized.

## 2026-04-11

- **Month containing 2026-04-11** - 1 entries summarized.

## 2026-04-10

- **Month containing 2026-04-10** - 1 entries summarized.

## 2026-04-09

- **Month containing 2026-04-09** - 1 entries summarized.

## 2026-04-08

- **Month containing 2026-04-08** - 1 entries summarized.

## 2026-04-07

- **Month containing 2026-04-07** - 1 entries summarized.

## 2026-04-06

- **Month containing 2026-04-06** - 1 entries summarized.

## 2026-04-04

- **Month containing 2026-04-04** - 1 entries summarized.

## 2026-04-03

- **Month containing 2026-04-03** - 1 entries summarized.

## 2026-04-02

- **Month containing 2026-04-02** - 1 entries summarized.

## 2026-04-01

- **Month containing 2026-04-01** - 1 entries summarized.

## 2026-03-31

- **Month containing 2026-03-31** - 1 entries summarized.

## 2026-03-30

- **Month containing 2026-03-30** - 1 entries summarized.

## 2026-03-29

- **Month containing 2026-03-29** - 1 entries summarized.

## 2026-03-28

- **Month containing 2026-03-28** - 1 entries summarized.

## What Works

Pre-commit pipeline (fix_errors, format, type_check, quality, tests); 6495 tests, 91.14% coverage (as of 2026-04-14); integration tests for projectBrief schema; Option C HTTP/SSE transport (Phase 1 and 2). Plan prompt and memory-bank-updater mandate register_plan_in_roadmap for new plan entry to prevent roadmap corruption.

## What's Left

See roadmap.md.
