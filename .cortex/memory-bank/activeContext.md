<!-- memory_type: preference -->
# Active Context: Cortex

**This file records completed work only.** For current status and upcoming work see [roadmap.md](roadmap.md).

## Completed Work (2027-01-01)

- ✅ **Expose deterministic project prompt capsules** - COMPLETE (2027-01-01) - Full Cortex Phase A 116e6d7cfc42: 10156 passed, no errors; seven focused tests pass. Two fresh process results identical, dirty source omitted; median 46.821% static context reduction on 12 fixed tasks, all 24 literal checks retained. No model quality, actual token cost, or provider cache claim; feature opt-in only.

- ✅ **Preserve temporal validity of reviewed project decisions** - COMPLETE (2027-01-01) - Reviewed validity, recurrence, conflicts, migration and rebuild verified. Full Cortex 10,166 passed, four skipped; 18 focused cases and 98.56% changed-line coverage. No default reviewed document or external dependency.

- ✅ **Qualify semantic hybrid retrieval for project memory** - COMPLETE (2027-01-01) - Offline model experiment measured but not integrated; owner requires model-free runtime. Lightweight lexical query expansion improved original paraphrase Recall@5 from 30% to 60%, additional Russian phrasings from 10% to 30%; exact 85% unchanged, MRR increased. 67 focused tests pass. Full ordered publication gate follows.

## Completed Work (2026-12-29)

- ✅ **Suspend and resume workflows at operator decisions** - COMPLETE (2026-12-29) - Added durable workflow waits with paused execution budgets, absolute deadlines, verified branch selection and nested recovery. Three MCP processes confirmed one continuation per run. Full gate passed 10,038 tests with four skipped, 92.11% overall and 460 of 474 changed lines covered.

- ✅ **Unify the operator decision queue in Cortex** - COMPLETE (2026-12-29) - Unified five review sources behind a bounded project-authorized queue. Session, preview and graph now select independent work during waits and recognize READY entries. Full gate passed 10,078 tests with four skipped, 92.15% overall and 465 of 479 changed lines covered.

- ✅ **Route managed Cortex updates through operator review** - COMPLETE (2026-12-29) - Managed updates now preserve the working package while a changed Synapse pin or host policy awaits independent review. Queue and status show the exact changes. Activation rechecks the package, authorization and responding MCP server. Full gate passed 10,119 tests with four skipped, 92.18% overall and at least 96% of changed lines covered.

- ✅ **Isolate test workflows from installed plugin settings** - COMPLETE (2026-12-29) - <!-- memory_type: status -->
Cleared inherited workflow settings in the shared test fixture so source tests use their temporary projects. Native plugin tests still set their own package. The full suite passed 10,119 tests with four skips and 92.18% coverage under a native launcher.

- ✅ **Cortex onboarding and workflow review [../reviews/review-cortex-onboarding-and-workflow-review-2026-12-29.md]** - COMPLETE (2026-12-29) - [Cortex onboarding and workflow review](../reviews/review-cortex-onboarding-and-workflow-review-2026-12-29.md) — Review report for Cortex onboarding and workflow review (2026-12-29); key findings summarized.

- ✅ **Synapse research and operational presentation checks [../analyses/analysis-synapse-research-and-operational-presentation-checks-2026-12-29.md]** - COMPLETE (2026-12-29) - [Synapse research and operational presentation checks](../analyses/analysis-synapse-research-and-operational-presentation-checks-2026-12-29.md) — Session analysis for Synapse research and operational presentation checks (2026-12-29); decisions and follow-ups recorded.

- ✅ **Adapt Demolab evidence research and operational presentation guidance (PARTIAL)** - COMPLETE (2026-12-29) - <!-- memory_type: status -->
Added three task-scoped Synapse rules, verified local selection and the Val-only chart, and measured a mobile visibility gap on the read-only dashboard. Publication and fresh startup checks remain open. Full gate passed 10,149 tests with four skipped and 92.22% coverage. [Evidence](../analyses/analysis-synapse-research-and-operational-presentation-checks-2026-12-29.md).

- ✅ **Synapse delivery and BackupHub preview [../analyses/analysis-synapse-delivery-and-backuphub-preview-2026-12-29.md]** - COMPLETE (2026-12-29) - [Synapse delivery and BackupHub preview](../analyses/analysis-synapse-delivery-and-backuphub-preview-2026-12-29.md) — Session analysis for Synapse delivery and BackupHub preview (2026-12-29); decisions and follow-ups recorded.

- ✅ **Adapt Demolab evidence research and operational presentation guidance** - COMPLETE (2026-12-29) - Published three task-scoped rules in Synapse 0639ccf and verified their content in Cortex and TradeWing. The Val-only chart matched all five values. The operator accepted the browser-only dashboard preview. The live mobile page still requires scrolling for source status and a maintenance warning. Cortex staged only the Synapse reference after startup verification. Full gate passed 10,149 tests, four skipped, with 92.22% coverage. All 12 focused tests passed after publication. [Delivery and live gap](../analyses/analysis-synapse-delivery-and-backuphub-preview-2026-12-29.md).

## Completed Work (2026-12-28)

- ✅ **Protect workflow file rollback from conflicting edits** - COMPLETE (2026-12-28) - Added a read-only preview and journaled rollback for verified workflow writes. Git conflicts and unowned edits stop restoration. Covered interrupted creation and access-time changes in review. The full gate passed with 91.81% global and 98.19% changed-line coverage.

- ✅ **Verify Cortex plugin packages against the running server** - COMPLETE (2026-12-28) - Added a reusable package verifier and CLI. Generated Codex and Claude stdio servers matched the expected wheel build and workflow contracts in disposable settings. The full gate passed with 91.84% global and 97.94% changed-line coverage.

- ✅ **Update Cortex automatically from Git main** - COMPLETE (2026-12-28) - Added managed POSIX launchers for both hosts, guarded Git fast-forwards, verification, fallback, pause and status. Scripted Git and real stdio tests used three distinct wheel builds and verified cleanup before fallback. No live enrollment. Coverage was 98.41% on changes and 91.91% overall.

- ✅ **Track loaded workflow dependencies across resume** - COMPLETE (2026-12-28) - Bound workflow recovery to actual entry points, scoped sources and host-reported late dependencies. Real restart checks preserved history and rejected changed or unavailable inputs. Both hosts accepted supported older launchers. Full gate coverage was 99.59% for changes and 91.93% overall.

- ✅ **Enforce test process deadlines during streaming output** - COMPLETE (2026-12-28) - Applied one monotonic test deadline to discovery, reads and exit. Cancellation targets the launcher and retains workspace ownership when teardown is uncertain. Full and selected Python and SwiftPM controls passed, with 99.51% coverage for changes and 92.00% overall.

- ✅ **Guard Cortex output and progress boundaries** - COMPLETE (2026-12-28) - Kept diagnostics off MCP stdout, shared typed workflow and quality events with CLI logging, and isolated optional delivery failures. A real stdio test verified reconnect and durable decisions. Full gate passed with 9,939 tests, four skipped, 92.03% overall and 114 of 114 measured changed lines covered.

- ✅ **Verify authority for durable operator decision requests** - COMPLETE (2026-12-28) - Added durable operator and system reviews through pipeline_handoff. Protected host attestations and exact review evidence are rechecked before single use. Refresh, revision, redaction and restart passed 53 new cases. Full gate passed 9,992 tests with four skipped, 92.07% overall and 392 of 392 measured changed lines covered.

## Completed Work (2026-12-27)

- ✅ **Verify the running Cortex MCP build and workflow capabilities** - COMPLETE (2026-12-27) - The health resource and diagnostic expose the loaded package build and a versioned capability fingerprint. The Python workflow client and plan execution CLI check required operations, contracts and pins before writes. Legacy or incomplete evidence fails closed for the requested action. Full Cortex checks passed, with 91.76% overall coverage and 183 of 183 changed source statements covered. A fresh local stdio session verified compatible startup.

- ✅ **Cortex dependency selection trial [../analyses/analysis-cortex-dependency-selection-trial-2026-12-27.md]** - COMPLETE (2026-12-27) - [Cortex dependency selection trial](../analyses/analysis-cortex-dependency-selection-trial-2026-12-27.md) — Session analysis for Cortex dependency selection trial (2026-12-27); decisions and follow-ups recorded.

- ✅ **Measure dependency-aware test selection without skipping final tests** - COMPLETE (2026-12-27) - Three historical change sets reached all 9,668 test IDs on the current arm64 checkout. Each fresh full run passed 9,664 tests with four unchanged conditional skips. The controls detected an omitted failure. Keep the current gate. See the [trial report](../analyses/analysis-cortex-dependency-selection-trial-2026-12-27.md).

- ✅ **Cortex workflow recovery study [../analyses/analysis-cortex-workflow-recovery-study-2026-12-27.md]** - COMPLETE (2026-12-27) - [Cortex workflow recovery study](../analyses/analysis-cortex-workflow-recovery-study-2026-12-27.md) — Session analysis for Cortex workflow recovery study (2026-12-27); decisions and follow-ups recorded.

- ✅ **Check Cortex recovery across combined workflow failures** - COMPLETE (2026-12-27) - The [recovery study](../analyses/analysis-cortex-workflow-recovery-study-2026-12-27.md) compared 129 transitions in 44 states. It detected three injected faults and found no genuine difference within the bound. Keep the study optional.

## Completed Work (2026-12-25)

- ✅ **Maintain Markdown links during plan archival and restore** - COMPLETE (2026-12-25) - <!-- memory_type: status -->
All five plan move paths now update outgoing links and incoming Markdown references in the recovery transaction. A fresh local MCP run passed 407 selected tests using a temporary index matching the checked-out Synapse revision. The public MCP smoke verified completion, identical retry and bulk archival across categories.

- ✅ **Repair existing links to archived plans** - COMPLETE (2026-12-25) - <!-- memory_type: status -->
The plan tool can preview or repair broken Markdown links to uniquely identified archived plans. It supports a target slug, an optional preview digest, conflict checks and rollback. Verified apply and a second unchanged run through local MCP on temporary documents.

- ✅ **Enforce typed workflow phase contracts (PARTIAL)** - COMPLETE (2026-12-25) - <!-- memory_type: status -->
Validated handoff evidence, separated tasks and configuration, exposed contract guidance and preserved replay. All 381 selected tests passed. The third focused gate flagged one overlong fixture. Step 3 still requires skill-pack binding and predicate validation.

- ✅ **Enforce typed workflow phase contracts** - COMPLETE (2026-12-25) - Validated phase inputs, results and resume outcomes against 28 built-in contracts. Checked skill-pack bindings before dispatch, removed arbitrary predicate evaluation and verified compatibility with exact receipt replay.

- ✅ **Execute workflow scenarios with deterministic stubs** - COMPLETE (2026-12-25) - Executed Do, Commit and Fix with deterministic call and artifact checks. Blocked selection now stops before implementation. A second MCP process recovered interrupted finalization without repeating completed work. All 199 selected checks and 9,472 full-suite tests passed.

- ✅ **Bind pipeline resume to workflow identity (PARTIAL)** - COMPLETE (2026-12-25) - <!-- memory_type: status -->
Implemented versioned run identity, attempt and decision evidence, passive inspection, guarded resume and authorized fresh runs. Recovery scenarios including two real restarts passed. The full gate timed out on four memory query tests. Confirm the full gate, review all eight criteria and finalize.

- ✅ **Bind pipeline resume to workflow identity** - COMPLETE (2026-12-25) - Verified exact workflow recovery with two real MCP restarts, original attempts and deadlines, source and selection checks, passive inspection, and separately authorized fresh runs. All eight criteria and 9,509 tests passed.

- ✅ **Preview Do and Commit decisions** - COMPLETE (2026-12-25) - Added passive Do and Commit previews with plan selection, acceptance conditions, staged scope, ordered checks and explicit runtime unknowns. Verified both public requests preserve project state and the Git index. All four criteria and 9,531 tests passed.

- ✅ **Show read-only pipeline run timelines** - COMPLETE (2026-12-25) - Added passive run timelines, bounded live event reads and correlated tool activity. Confirmed all nine criteria, including history after cleanup, with 9,566 passing tests.

- ✅ **Diagnose Cortex environment readiness (PARTIAL)** - COMPLETE (2026-12-25) - <!-- memory_type: status -->
Added passive readiness reporting for Cortex and Synapse versions, live tool and phase availability, active adapter, executable permissions and timeout sources. Fresh stdio confirmed unchanged files and 14 tools. Two empty-workspace tests timed out during ancestor scans. Fix the scans, verify the full suite and review all four criteria.

- ✅ **Diagnose Cortex environment readiness** - COMPLETE (2026-12-25) - Added passive Cortex and Synapse compatibility, workflow capabilities, adapter, executable and timeout diagnostics. Verified unchanged health fields and 14 tools, a bounded redacted response and no workspace changes. All four criteria and 9,608 tests passed.

- ✅ **Document Cortex workflows with reproducible demos** - COMPLETE (2026-12-25) - Linked thirteen workflow examples from the README and checked their results in two isolated runs. Verified recovery choices, Swift test decisions and rejection of incorrect documentation. All six criteria and 9,615 tests passed.

## Completed Work (2026-12-04)

- ✅ **Keep Cortex Commit running through authorized phases** - COMPLETE (2026-12-04) - Published commit procedure carries authorized preparation, polling, targeted repair, and bounded rechecks through the same turn. Focused verification passed for packaging, workflow, and native gate.

## Completed Work (2026-12-03)

- ✅ **Keep Cortex runtime state local and retire the operations log** - COMPLETE (2026-12-03) - Kept project SQLite state outside Git, preserved legacy timeline and experience, and retired Markdown operations-log writes.

## Completed Work (2026-12-01)

- ✅ **Enforce descriptive names in Cortex quality gates** - COMPLETE (2026-12-01) - Cortex now requires names that describe their domain role. The shared quality worker rejects recognized tracking prefixes in new Swift or Python declarations and filenames, with exact sourced exceptions for legitimate names. Native Do and staged Commit fixture probes rejected both TW05 examples and the filename. The full M1 gate passed 9,133 tests with four skipped and 92.26% coverage.

- ✅ **Enforce plan acceptance criteria** - COMPLETE (2026-12-01) - Versioned Cortex plans require checkable mandatory criteria before readiness and passing results with linked evidence before completion. Native MCP probes verified the 94.4% refusal, 95% retry, alternate completion routes and legacy compatibility. The fresh M1 gate passed 9,158 tests with four skipped and 92.17% coverage.

- ✅ **Run commit SwiftPM tests once on the final staged tree** - COMPLETE (2026-12-01) - The optional staged-final SwiftPM path runs the full suite after the mandatory guards on the prepared Git tree. The public gate regression confirms one worker launch, same-tree verification and single-use authorization for both staged modes. Cortex gate da0f3911eff4 passed 9,160 tests with four skipped and 92.17% coverage. TradeWing activation remains outside this plan.

- ✅ **Preserve single Cortex commit verification across client disconnects** - COMPLETE (2026-12-01) - One supervised worker runs ordered verification and commits the exact authorized tree after disconnect. The focused Cortex gate passed, and the fixture recorded a single suite invocation with idempotent reconnects and rejection of failed or changed inputs.

## Completed Work (2026-11-30)

- ✅ **Restart ordered Cortex Commit checks** - COMPLETE (2026-11-30) - Ordered shared verification now stops at the first blocker and both Cortex Commit entries restart from the first check after a repair. The authenticated worker and Git reference guard bind local commit creation to the exact final candidate. Full native quality passed with 9,104 tests and 92.20% coverage. A fresh MCP connection verified scoped rumdl and stale authorization routing.

- ✅ **Restart scoped Cortex Fix checks** - COMPLETE (2026-11-30) - Both public Cortex Fix paths now run one ordered verification pass per scope, stop at the first blocker, and restart after a targeted repair changes the input. Markdown and docs profiles avoid build and suite starts. Coverage reporting uses completed measured evidence against the unchanged project threshold. Source-backed ordered-all passed 9,070 tests at 92.20% coverage, and 169 focused cases passed.

- ✅ **Archive and restore Deferred plans** - COMPLETE (2026-11-30) - Added operator-approved Deferred archive and restore using the shared recovery journal. Preserves plan history, links and outstanding dependencies and restores current status. Native quality passed with 9,096 tests and 92.22% coverage.

- ✅ **Archive and restore Reference plans** - COMPLETE (2026-11-30) - Completed the verified operator-authorized Reference archive and restore lifecycle. The native serial gate passed all 12 checks with 9,088 tests passed, four skipped, zero timeouts, and 91.99% coverage against the unchanged 90% threshold. The 34 approved legacy worktree fixtures were excluded, and the Git guard recorded zero attempts.

- ✅ **Run Cortex commit tests without linked worktrees** - COMPLETE (2026-11-30) - <!-- memory_type: status -->
Replaced linked Git fixtures with simulated discovery responses and a separate index in the disposable checkpoint repository. The 58 focused tests passed in the main checkout.

## Completed Work (2026-11-29)

- ✅ **Require operator approval for persistent plan blocks** - COMPLETE (2026-11-29) - Protected manual holds with administrator policy, reconciled dependency status with the roadmap, and continued Do after run-local skips. Verified native and stdio MCP Do paths. Full quality gate passed with 9,130 tests, four skipped, and 92.14% coverage.

- ✅ **Report timings from quality logs** - COMPLETE (2026-11-29) - Verified the existing read-only CLI on fresh controller events from real Cortex MCP calls and a retained Swift/XCTest transcript. Repeated checkpoint wall times and individual durations stayed distinct. Both focused regressions passed, and input hashes were unchanged.

- ✅ **Recover completed quality receipts after MCP reconnect** - COMPLETE (2026-11-29) - Excluded rotating Cortex lease and telemetry metadata from Swift test fingerprints while preserving separate ownership checks. Verified same-run receipt adoption and source-drift invalidation across actual stdio server restarts with a synthetic Swift driver. Full Cortex gate passed with 9,131 tests, four skipped, and 92.15% coverage.

## Completed Work (2026-11-28)

- ✅ **Guard the active Cortex plan block transition** - COMPLETE (2026-11-28) - Implemented the guarded active-plan transition to BLOCKED, passed 221 focused tests and corrected four live TradeWing plans through the local source runtime.

- ✅ **Verify guarded plan blocking and dependency resync** - COMPLETE (2026-11-28) - <!-- memory_type: status -->
Preserved dependency unblocking when completion omits the archive filename. Verified the guarded operator block and existing completion behavior with the full Cortex quality gate and CI parity checks.

## Completed Work (2026-11-26)

- ✅ **Archive cancelled plans** - COMPLETE (2026-11-26) - <!-- memory_type: status -->
Added digest-guarded preview and archival for operator-cancelled plans. Historical roadmap references and dependency blockers survive the move. Verified with a fresh MCP server and the full quality gate.

- ✅ **Reuse verified SwiftPM final tests** - COMPLETE (2026-11-26) - <!-- memory_type: status -->
Standard SwiftPM commits reuse verified, complete Phase A tests by default when inputs and coverage still qualify. A trusted local opt-in caches SHA-256 for regular-file symlink targets and rejects directory links. The staged-commit reference hook runs directly while preserving branch and tree validation.

## Completed Work (2026-11-25)

- ✅ **Verify delayed SwiftPM runner teardown** - COMPLETE (2026-11-25) - <!-- memory_type: status -->
On macOS, verify process lineage through the remaining SwiftPM cancellation window after the launcher exits. A detached runner that finishes cancellation can release the exact worker lease, while uncertain teardown continues to block reuse. The full Cortex gate passed with 9,076 tests and 92.06% coverage.

## Completed Work (2026-11-24)

- ✅ **Recover confirmed quality-worker leases** - COMPLETE (2026-11-24) - <!-- memory_type: milestone -->
Reconcile completed worker attempts under the existing workspace mutex and log successful recovery. The attempt identity prevents stale receipts from authorizing reuse after PID reuse. Legacy timeout receipts with uncertain descendant completion remain occupied. Full gate passed with 9,064 tests, four skipped, and 92.18% coverage.

- ✅ **Verify SwiftPM timeout teardown** - COMPLETE (2026-11-24) - <!-- memory_type: problem -->
A failed SwiftPM timeout on macOS now permits a fresh detached gate after verified process teardown. Completion remains tied to the exact worker attempt. Live descendants, escaped descendants, and unavailable lineage inspection keep the lease occupied. A native XCTest timeout and subsequent passing gate reproduced recovery. The full Cortex gate passed with 9,075 tests, four skipped, and 92.07% coverage.

- ✅ **Stabilize quality gate regression fixtures** - COMPLETE (2026-11-24) - <!-- memory_type: status -->
The SwiftPM teardown fixture waits for its runner and checks kernel identities for the processes it owns. The cached-result test uses a separate wait budget. Quality-worker recovery tests now have their own module. Phase A and CI parity passed with 9,075 tests and 92.07% coverage.

## Completed Work (2026-11-22)

- ✅ **Fix the public cortex-do entry point** - COMPLETE (2026-11-22) - <!-- memory_type: status -->
Updated the project Codex skill to open Synapse’s public `do-loop.md` prompt. Verified the target against the Synapse prompt manifest and confirmed that each iteration still runs the internal `do.md` prompt.

## Completed Work (2026-11-21)

- ✅ **Migrate Cortex to FastMCP 4 and MCP SDK 2** - COMPLETE (2026-11-21) - <!-- memory_type: status -->
Upgraded to FastMCP 4.2.4 and MCP SDK 2.3.0. Preserved root discovery and change notifications for legacy clients, used the launch directory for modern clients, and updated stdio, Streamable HTTP, and quality-worker ownership. Phase A and CI parity passed with 9,040 tests and 92.16% coverage.

- ✅ **Reuse verified Swift tests in the standard commit workflow** - COMPLETE (2026-11-21) - The standard commit handoff now records Phase A SwiftPM evidence and preserves its result when Step 12 requests fresh checks. The final worker checks Markdown again and runs the full suite whenever the project input declaration or matching evidence is unavailable.

- ✅ **Expose Cortex workflows as project Codex skills** - COMPLETE (2026-11-21) - Added the cortex-plan, cortex-do, and cortex-commit project skills. Each forwards to its canonical Synapse prompt through the configured Cortex MCP. Codex discovered all three from the Cortex checkout. Verified the links and passed Cortex Phase A and CI parity.

## Completed Work (2026-11-20)

- ✅ **Aggregate Swift runner summaries and reject incomplete test runs** - COMPLETE (2026-11-20) - Aggregated independent Swift Testing and XCTest summaries; explicit failures and incomplete runners remain red. Kept only the documented SIGBUS teardown case and reported known issues separately. Cortex focused job 7bc0d0b00328 passed 96 tests; two existing logs replayed at 8 and 11,121 tests.

- ✅ **Verify local Cortex staged-final Swift and runner diagnostics** - COMPLETE (2026-11-20) - <!-- memory_type: status -->
The opt-in staged-final adapter, worker identity and Swift summary fixes are validated locally. Default behavior remains off. A full local TradeWing pilot passed Swift and parity but did not complete its second same-owner check before the timestamp correction; the corrected real-project acceptance remains open.

## Completed Work (2026-11-18)

- ✅ **SwiftPM final-gate test evidence** - COMPLETE (2026-11-18) - <!-- memory_type: status -->
The opt-in final gate retains full SwiftPM test evidence only while the same commit run and MCP session can prove matching inputs. A native M1 Swift fixture confirmed a fresh final gate can report zero new tests after a declared documentation-only change.

- ✅ **Early Markdown failure in full Swift gates** - COMPLETE (2026-11-18) - <!-- memory_type: status -->
A full detached Swift gate stops before tests when required Markdown already blocks. If early Markdown passes, the full tests and authoritative final Markdown check still run.

## Completed Work (2026-11-17)

- ✅ **Swift Testing summary parsing** - COMPLETE (2026-11-17) - <!-- memory_type: status -->
Read pass or fail from the Swift Testing run summary line. Status words in individual test names no longer misclassify the run or prevent coverage reporting. Added regression tests for mixed output; the Cortex quality gate and applicable CI parity checks passed.

- ✅ **Quality worker cleanup and final gate timeout** - COMPLETE (2026-11-17) - <!-- memory_type: milestone -->
Reap completed detached workers before checking checkout ownership and retain the lease for live workers. Step 12 inherits the project test timeout. Phase A passed with 8,963 tests and 92.24% coverage.

- ✅ **SwiftLint commit gate** - COMPLETE (2026-11-17) - <!-- memory_type: problem -->
Enforce strict SwiftLint and baseline-free error checks for opted-in Swift projects. The final gate checks SwiftLint again when only its configuration changes.

- ✅ **Idle quality worker cleanup** - COMPLETE (2026-11-17) - <!-- memory_type: status -->
Reap detached quality workers after they exit even while the owner is idle. Regression coverage verifies another server can take the lease once the worker exits.

## Completed Work (2026-11-16)

- ✅ **Cortex uv launch verification (PARTIAL)** - COMPLETE (2026-11-16) - <!-- memory_type: status -->
PARTIAL - Repository uv launch contract and controlled test state implemented; existing A/B/C preserved. Contract 003582c4b59d and final unit/static e8c6b1827929 passed eight checks plus Markdown, zero errors/warnings. Real f9e5b4ab269d: 32 run, 31 passed, one DNS failure before Cortex Initialize, zero skipped; actual owned cache/tools and uv0.13.8 proven. Real plugin/wheel/startup, full gate and Step12.7 remain unverified. No real retry, commit or push. Separate approved standalone uv/uvx update0.7.9 to0.13.8 succeeded without PATH/permission changes. Remaining prerequisite: authorized DNS/network for the genuine dependency fetch; hostname/dependency redacted and unknown.

- ✅ **Cortex DNS prerequisite remains blocked** - COMPLETE (2026-11-16) - <!-- memory_type: preference -->
Read-only follow-up: retained f9e5b4ab269d full URLs were redacted, so historical hostname/dependency and precise package-fetch subphase are unrecoverable. Exact-checkout UVX was not fetching GitHub source. One ordinary getaddrinfo(pypi.org,443) in the same M1 default executor failed socket.gaierror errno8; no explicit permission/network-policy rejection. Current proxy/index overrides absent. Recovery unproven: no HTTPS/install/plugin/full-gate retry, route/executor/DNS/proxy/TLS change or publication. Source unchanged; same allowed workflow needs working normal DNS/HTTPS.

- ✅ **Verbose packaged retry confirms DNS blocker** - COMPLETE (2026-11-16) - <!-- memory_type: problem -->
PARTIAL - One authorized verbose packaged retry13e8c975f82d failed again:1run/0passed/1failed/0skipped,pytest1,UVexitnotexposed. Safe retained stderr proves pypi.org simple-index metadata request for fastmcp during dependency resolution before Cortex Initialize, then DNS lookup failure after3 internal retries3.2s. Security synthetics336a6fd61885:23/23passed; final actual seven non-test checks plus Markdown green. No further real/plugin/full/DNS attempt or publication. Bounded sanitized JSON retained; same uv/uvx0.13.8 and unchanged guard. Normal authorized DNS/HTTPS remains prerequisite.

- ✅ **DNS differs by execution context** - COMPLETE (2026-11-16) - <!-- memory_type: status -->
Read-only comparison: both pypi.org and github.com fail system DNS with errno 8 in managed parent and actual fixture environment; both resolve and return HTTPS HEAD 200 in separately approved ordinary M1 parent and fixture contexts, using the same Python and checkout. No package or Cortex test was run. Execution-context difference measured; restricted networking is the leading explanation, exact resolver mechanism unproven. Official networked gates still need supported authorization with filesystem safeguards. No DNS, proxy, VPN, settings or permissions changed.

- ✅ **Cortex 1.2.0 release prepared, publication blocked** - COMPLETE (2026-11-16) - <!-- memory_type: status -->
PARTIAL: The owner requested a proper release. Latest GitHub release is 1.1.1 and remote main still matches the authorized d896464f base. Prepared 1.2.0 package/runtime/editable lock alignment and an explicitly unreleased root changelog; static metadata agrees and dependency resolution is preserved. No build or test retry. Official networked verification requires an owner-granted network-only execution mode retaining filesystem protection; this tool exposes only unsandboxed escalation. Full fresh native gate, at least 90 percent coverage, Step 12.7, maintainer review, artifacts and exact-SHA CI remain pending. No commit, push, tag, upload or active TradeWing change.

- ✅ **Restore packaged Cortex installation and public CI smoke** - COMPLETE (2026-11-16) - <!-- memory_type: status -->
Pinned available rumdl 0.1.96, encoded local wheel paths, corrected Markdown, and required the real Codex startup smoke in CI.

- ✅ **Honor busy responses in public quality smoke** - COMPLETE (2026-11-16) - <!-- memory_type: status -->
Keep real pass and fail assertions while waiting for the workspace lease; require stable ownership for every exposed job handle.

- ✅ **Use a safe import path for synthetic workers** - COMPLETE (2026-11-16) - <!-- memory_type: status -->
Prevent the helper named types from shadowing Python standard library modules in Linux fixture processes. All ownership tests passed on Linux.

- ✅ **Retire optional Project Access operations** - COMPLETE (2026-11-16) - <!-- memory_type: status -->
Remove the dedicated access feature without replacing it or changing host or workflow security. Full Cortex gate passed.

- ✅ **Repair retired guide reference** - COMPLETE (2026-11-16) - <!-- memory_type: status -->
Link to the historical source revision of the retired guide instead of a removed local path. Both GitHub Markdown checks and the full Cortex gate passed.

- ✅ **Delegate project discovery and exclusions to SwiftFormat** - COMPLETE (2026-11-16) - <!-- memory_type: status -->
Call SwiftFormat once from the project root in its native directory mode. Preserve the version pin and the separate Apple formatter behavior.

## Completed Work (2026-11-15)

- ✅ **Cache-independent official Markdown gate review draft** - COMPLETE (2026-11-15) - <!-- memory_type: problem -->
Prepared an uncommitted scope C fix with approved rumdl0.1.45 package/dependency pins and bounded installed-file provenance, preserving rules/scope/lint failures. Native C selection45 passed with all checks and Markdown green; full suite not certified. Separate A/B implementation remains blocked on3 synthetic process permission failures; no live TradeWing or configuration changes.

- ✅ **Cache-independent approved Markdown tool** - COMPLETE (2026-11-15) - Implemented approved installed rumdl 0.1.45 resolution and exact package pins; native C selection 45 passed, 0 failed with all checks and Markdown green. Selected scope only; A/B remains separately blocked; uncommitted code ready for review.

- ✅ **Owned quality workflow verification (PARTIAL)** - COMPLETE (2026-11-15) - <!-- memory_type: problem -->
Cooperative lifecycle and genuine owned-session fixtures are verified by scoped Cortex gates. Packaged diagnostics now prove the unchanged uvx refresh fails to open the previously prohibited cache .git target with errno 1 (receipt b6a74bed1d02: 9 selected, 8 passed, 1 failed, 0 skipped). Seven synthetic diagnostics and editable protocol pass. No retry or workaround followed. Full final gate, Step 12.7 and publication remain BLOCKED; original checkout preserved.

## Completed Work (2026-11-14)

- ✅ **Approved project access** - COMPLETE (2026-11-14) - Implemented opt-in manage_file project_access with exact approved text reads, structured SELECT-only SQLite snapshots, and pinned existing-script jobs with durable status and duplicate prevention. Tool count stays 14. Fresh full quality gate passes with four workers; 58 feature cases pass. TradeWing remains disabled pending operator-approved policy and server install/restart. Local validation needs project Python on PATH and no inherited startup opt-out.

- ✅ **TradeWing connection plan and project-access commit preparation** - COMPLETE (2026-11-14) - <!-- memory_type: problem -->
Prepared a read-only connection plan from the existing visible chat history. Configuration-only activation is blocked by the sibling TradeWing_Data root, new-directory semantics, compressed reader output and progress handling. Confirmed v6 prepares a partial archive, not certified complete profiles. Scoped follow-up plan registered; no TradeWing access, installation, restart or working calculation performed. Commit quality passed after one Markdown whitespace fix; all 25 CI parity script invocations passed.

## Completed Work (2026-11-12)

- ✅ **Repository Git LFS via Cortex MCP** - COMPLETE (2026-11-12) - <!-- memory_type: status -->
Extended session() with lfs_status, lfs_install, and lfs_track. Verified the stdio entry point against Git LFS 3.8.1 in a disposable repository, including local filters and hooks, repeat tracking, and an unchanged index.

## Completed Work (2026-11-10)

- ✅ **Project-selected Swift formatter** - COMPLETE (2026-11-10) - <!-- memory_type: status -->
COMPLETE: Read-only source checks and autofix share one formatter selection. Project SwiftFormat configuration or version pin overrides build-system defaults; exact pins, missing tools and conflicting configurations fail closed. Both paths use bounded owned-source batches and exclude dependency checkouts. All 76 selected formatter, adapter and source-check tests passed with clean quality and type checks; full-suite coverage was not measured.

- ✅ **Tracked submodule checkpoint preservation** - COMPLETE (2026-11-10) - <!-- memory_type: status -->
Preserved tracked submodule targets in commit-preflight checkpoints using a private index and the existing HEAD/index parent contract, without capturing submodule contents or changing the original index or worktree. Five new disposable-repository cases cover staged and unstaged targets, mixed file changes, and excluded contents. Direct regression proof passed 77 tests; expanded selected quality gate passed 93 tests. Synapse advanced to published 43d1d387 for JIT Metal resource packaging and strict-check compatibility.

- ✅ **Selected Swift build timeout budget** - COMPLETE (2026-11-10) - <!-- memory_type: status -->
Selected read-only Swift builds now use explicit BUILD_TIMEOUT, then the configured gate test_timeout, then the existing 300-second fallback. Invalid or nonpositive overrides fail closed; real timeouts remain failures. Ordinary adapter behavior and every quality stage remain unchanged. Scoped regression gate: 121 passed, no failures or skips.

- ✅ **Precise provenance timestamp validation** - COMPLETE (2026-11-10) - <!-- memory_type: status -->
Work-entry metadata remains canonical while prose citations retain calendar-valid seconds, fractions and timezone. Complete token validation rejects invalid calendar dates, times and offsets. Numeric triplets require calendar signals; explicit basis-point units identify quantity grids. Contract docs and synthetic regression coverage updated; scoped gate passed 106 tests.

## Completed Work (2026-11-09)

- ✅ **FPF practices in implementation review, scoped context, and shaping** - COMPLETE (2026-11-09) - <!-- memory_type: status -->
Implementation review verifies the initiating request and plan against observed evidence. Scoped context distinguishes current project rules, the selected plan, history, and evidence. Shaping records preserve observable triggers for revisiting dependent decisions. Fresh Cortex quality gate and scoped MCP smoke passed.

- ✅ **Quality-gate project budget and selected-test checks** - COMPLETE (2026-11-09) - <!-- memory_type: preference -->
Shipped in commit b50d211c: .cortex/config/quality-gate.json project test budget (default 900s, configure_quality_gate handoff operation), explicit selected-test gate runs (pytest -k / swift --filter with test_filter task key, selected-source non-mutating checks, scoped receipts that never certify full-suite coverage), and /cortex/fix structural remediation (function-length and 400-line caps satisfied via helper extraction, spec-tuple DRY, extract_swift_test_counts relocation to swift_test_diagnostics). Full quality gate green (0 errors), docs gate green, CI parity passes green.

## Completed Work (2026-11-02)

- ✅ **Session checkpoint feature and gate remediation shipped** - COMPLETE (2026-11-02) - <!-- memory_type: status -->
Added session(operation="checkpoint") commit-preflight checkpoints (durable refs/cortex/checkpoints ref, no stash/HEAD fallback) with dispatcher wiring, env-scoped git runner, tests, and API docs; commit-preflight prompts moved to the checkpoint contract. Cleared the gate-blocking Swift spelling-checker defects (42 pyright errors, 11 cspell hits) in the Synapse submodule and added the multibyte dictionary word. Full quality gate green twice (preflight_passed, 0 errors, predictions 6 HIT/0 MISS), slow suite 18/18, docs gate green; CI run #824 failures attributed to the pre-fix committed state.

## Completed Work (2026-10-28)

- ✅ **Spelling backlog lexical adjudication and scoped verdict-maintenance commits** - COMPLETE (2026-10-28) - <!-- memory_type: status -->
Fix-quality delegation adjudicated all 333 distinct honest-gate spelling tokens (2061 findings): 275 dictionary words, 19 inert ignoreWords, 2 line-scoped fixture directives, one source wording fix; mispellled/mispellledwordzz stay flaggable and real-checker e2e assertions pass. Root check_spelling.py exits 0 over 1526 files. Commit pipeline Phase A green with parity Pass1/Pass2 zero failures and Pass3 skipped (no DocC step); work split into scoped commits for spelling-verdict maintenance, canonical-read test typing, and readiness-publication isolation. pipeline_handoff empty-request publication defect worked around with explicit data argument; result files verified on disk.

## Completed Work (2026-10-25)

- ✅ **Canonical-read follow-up commit blocked by false-green spelling gate** - COMPLETE (2026-10-25) - <!-- memory_type: problem -->

- ✅ **Repair false-green spelling subprocess verdicts** - COMPLETE (2026-10-25) - Completed narrow fail-closed spelling maintenance: deterministic installed cspell 8.6.1 preflight, supported lint CLI, original verdict/diagnostic preservation, bounded owned-group timeout cleanup, required-script failure, consumer/public regressions, and synchronized docs. Inline review no_gaps; 68 focused cases pass; changed CLI coverage97.18%, backend100%. Real installed-tool clean/finding verdicts0/1 and public fault/success paths verified. Existing spelling backlog and original public smoke success failure remain unsuppressed; no dictionary waiver or commit.

- ✅ **Spelling verdict maintenance pipeline 2026-10-25 [../analyses/analysis-spelling-verdict-maintenance-pipeline-2026-10-25-2026-10-25.md]** - COMPLETE (2026-10-25) - [Spelling verdict maintenance pipeline 2026-10-25](../analyses/analysis-spelling-verdict-maintenance-pipeline-2026-10-25-2026-10-25.md) — Session analysis for Spelling verdict maintenance pipeline 2026-10-25 (2026-10-25); decisions and follow-ups recorded.

- ✅ **Do Loop Post-Prompt Analysis 2026-10-25T13-49 [../analyses/analysis-do-loop-post-prompt-analysis-2026-10-25t13-49-2026-10-25.md]** - COMPLETE (2026-10-25) - [Do Loop Post-Prompt Analysis 2026-10-25T13-49](../analyses/analysis-do-loop-post-prompt-analysis-2026-10-25t13-49-2026-10-25.md) — Session analysis for Do Loop Post-Prompt Analysis 2026-10-25T13-49 (2026-10-25); decisions and follow-ups recorded.

- ✅ **Blocked Spelling Verdict Commit Pipeline 2026-10-25T21-44 [../analyses/analysis-blocked-spelling-verdict-commit-pipeline-2026-10-25t21-44-2026-10-25.md]** - COMPLETE (2026-10-25) - [Blocked Spelling Verdict Commit Pipeline 2026-10-25T21-44](../analyses/analysis-blocked-spelling-verdict-commit-pipeline-2026-10-25t21-44-2026-10-25.md) — Session analysis for Blocked Spelling Verdict Commit Pipeline 2026-10-25T21-44 (2026-10-25); decisions and follow-ups recorded.
Original feature commit 813d42eb is pushed. Two test-helper type-ignore suppressions were replaced with TypedDict/Unpack in the working tree; Pyright is clean, 41 focused canonical regressions and direct real-worktree helper smoke pass. No follow-up commit was created: the shared spelling wrapper masks operational exit codes, --files-only is unsupported, and a compatible direct scan reports 1773 issues in 444 files. See .cortex/plans/repair-false-green-spelling-subprocess-verdicts.md, registered as an ASAP blocker. Retain failed commit pipeline 208485110956 and snapshot 915540b114d62ecf724378c9eb64cae3455b47d5 for recovery; do not resume commit from a false green or expand into bulk spelling fixes without a separate authorized pass.

## Completed Work (2026-10-24)

- ✅ **Phase: Investigate manage_file MCP Tool Failure** - COMPLETE (2026-10-24) - Root cause identified and fixed: the AttributeError came from a transient mid-refactor state of the in-progress canonical-reads work where the isinstance(candidate, CanonicalLocalState) narrowing line was accidentally dropped from _local_freshness, letting an enum value reach .exists(). The narrowing was restored (patch applied and verified), manage_file read/write paths re-verified through 11 focused canonical-read regression tests plus live MCP reads; no product defect remains outside that transient state.

- ✅ **Canonical read access to approved plans across worktrees** - COMPLETE (2026-10-24) - Legitimate linked worktrees can now explicitly read current approved plans and validated conclusions from canonical main: plan() list/get and manage_file() read accept source=canonical backed by git-verified main-worktree identity (exact-one listed local worktree, shared common dir, real-path symlink containment), with single exact-byte captures feeding parsing and provenance, final coherence gates (bytes, list membership, canonical HEAD), local freshness incl. ambiguous/unsafe/unreadable reporting, closed artifact-report reads for result references, and canonical identity exposed via the existing cortex://structure resource. Defaults remain local; every write/lifecycle operation rejects canonical source; canonical reads never write to or initialize the canonical root and never rebind the local root. Verified by 41 focused deterministic regressions across real linked git worktrees plus Cortex gates: run_quality_gate 8/8 checks, 8577/8577 tests passed, coverage 92.03%; run_docs_gate all green; docs/api/tools.md documents the public workflow.

## Completed Work (2026-10-21)

- ✅ **Close ExperienceStoreCore SQLite connections deterministically** - COMPLETE (2026-10-21) - ExperienceStoreCore now closes every acquired SQLite connection after the existing transaction context exits, including configuration and initialization failures. Five real SQLite regressions prove commit, rollback, original exception propagation and retained-handle closure. Synthetic 20-session recovery scans repeated five times held descriptors at 6 without GC. Fresh governed full gate passed 8282 tests with 4 skipped, 91.9% global coverage and 100% store_core line coverage; static checks, Markdown and Docs Phase B passed. Inline review found no gaps. Source-only; no commit, deployment, restart, live database cleanup or unrelated plan completion.

- ✅ **Repair canonical plan registration identity and consistency** - COMPLETE (2026-10-21) - Canonical live-row identity and fence-aware section/insertion boundaries preserve narrative, custom sections, history and typographic separators; lifecycle precedence, noncomplete guard, original-preimage locking and guarded rollback retained. Sixteen fence cases plus policy-refusal preservation passed. Fresh full governed gate8283passed0failed4skipped,91.9%global and95.45%changed-registration executable coverage; Docs gate passed; inline review no_gaps. Approved SQLite lifetime correction removed the prior verification blocker. Source-only, not committed or deployed; shared MCP not restarted.

- ✅ **Verify uncertain pipeline phase-result writes before retry** - COMPLETE (2026-10-21) - Existing phase-result publication now returns typed run/request/result receipts and supports read-only exact/missing/uncertain/conflicting verification plus fail-closed replay. Exact replay preserves bytes, timestamps, history and experience; separated config participates in identity. Original-envelope routing and inherited live foreign-only ownership refuse unsafe access. Added88 deterministic cases; fresh governed source gate8371passed0failed4skipped,91.94%global,100%changed(206/206); isolated real API smoke and inline no_gaps review passed. Source-only, uncommitted and undeployed; accepted registration/SQLite and foreign work preserved.

- ✅ **Revision-bound plan-scoped context packets** - COMPLETE (2026-10-21) - Existing scoped context now carries typed exact-byte revision/provenance manifests, compact goal/status/declared dependency readiness/prohibitions/open-decision evidence and explicit missing/conflicting/stale inputs. Existing root-isolated TTL cache revalidates only selected source revisions/membership, preserves unrelated cache hits and refuses incoherent assembly; no new store or authority resolution. Added58 deterministic cases; fresh governed source gate8429passed0failed4skipped,92.03%global,98.73%changed(544/551); disposable real-file source API smoke and inline no_gaps review passed. Docs updated; accepted registration/SQLite/phase-result and foreign work preserved. Source-only, uncommitted and undeployed; shared MCP not restarted.

- ✅ **Guard missing phase-result replay preconditions** - COMPLETE (2026-10-21) - Missing phase-result verification/replay now validates existing manifest run/pipeline and conflicting overlapping canonical typed separated configuration before allowing MISSING. Legitimate absent/initialized/compatible/new-key publication and exact byte-idempotent replay remain valid; complete/partial evidence and ownership/locking unchanged. Eight failing-before public API regressions retained with unchanged production SHA;34 new cases,323 focused assertions pass. Fresh governed full gate PID62902 passed8463tests0failures4skips,92.03%global,9/9(100%)corrective executable coverage; all format/lint/structural/type/Markdown, smoke, compile/import, LSP, Docs Phase B and inline no_gaps review pass. Preserved original archived phase-result identity/completion/history with appended actual corrective source reacceptance; all51 nonowned baseline artifacts and prior shared docs preserved. Source-only, uncommitted/undeployed; shared MCP not restarted; typed refusal untouched and remains parent-held.

- ✅ **Typed refusal outcomes for existing guarded operations** - COMPLETE (2026-10-21) - Implemented finite STALE_BASE and POLICY_BLOCKED outcomes at existing guarded Markdown and execution-owner refusal branches, with observed raw revision/target and accurate post-replacement mutation evidence; DECISION_REQUIRED excluded because no existing decision boundary exists. Narrow CLI consumes exact codes and fails closed on uncertain responses without retry. All original guards preserved; roadmap task-lock refusal now matches preview/apply. Added73 isolated cases;327 focused assertions pass, real disposable CLI preview/apply/stale/readback-noop/policy and source API smoke pass. Accepted full gate PID57031:8536passed0failed4skipped,92.05%global; changed backend129/135(95.56%), CLI27/27(100%), combined156/162(96.30%). Inline no_gaps, compile/import and final LSP pass. Preserved prior accepted/foreign work. Source-only, uncommitted/undeployed; shared MCP not restarted.

## Completed Work (2026-10-13)

- ✅ **Guarded Memory Bank entry repairs and date-signal timestamp semantics** - COMPLETE (2026-10-13) - <!-- memory_type: status -->
manage_file patch_document now repairs .cortex/memory-bank/activeContext.md and progress.md: operator-approved single-line entry-prose repairs only, with entry labels (first bold span), list/check-box syntax, comments, status/lifecycle markers, headings and Markdown blocks frozen; entry insertion, deletion, reordering and duplicate lines rejected; sole-root SDK integration test covers preview/apply/stale evidence. Timestamp validation treats slash/hyphen numeric triplets as date citations only with a calendar signal (3+ digit year field, month-sized leading field, or two day-sized leading fields), so inventory counts like 21/34/43 no longer surface as invalid dates; current-year typo check applies to work-entry timestamps only. Commit-prompt DocC Pass 3 gained an applicability gate (runs exactly when the repo's quality.yml defines the DocC step; CI without the step records skip-with-evidence, while missing Sources with the step defined stays blocking), replacing per-commit operator waivers.

## Completed Work (2026-10-11)

- ✅ **Context occupancy exact-match session binding** - COMPLETE (2026-10-11) - <!-- memory_type: preference -->
Occupancy reads require the caller's harness session_id captured from the SessionStart hook (session log host_session_id); exact-match only, TTL-stale or foreign snapshots render UNAVAILABLE, and unbound callers never see any snapshot. Sole-fresh-snapshot heuristic removed; 87 focused tests pass.

## Completed Work (2026-10-10)

- ✅ **Truthful quality-gate reporting for Swift compile failures and cached gate retries** - COMPLETE (2026-10-10) - <!-- memory_type: problem -->
SwiftTestStatus.COMPILE_FAILURE now captures distinct compiler error lines, and the Swift adapter reports zero executed/failed tests when no summary is parsed while surfacing compile errors; delivered gate retries label cached_result/cached_job_id/cached_started_at/cached_completed_at with force_fresh unchanged. Tests cover compiler-vs-success/teardown signal precedence, cache provenance and fresh bypass. Real SwiftPM compile-failure temporary-package smoke (missingSmokeSymbol) yields zero tests, compile_failure status and a preserved diagnostic; actual delivered-envelope file smoke confirms cached markers/times with original bytes unchanged. Tests split into test_swift_adapter_diagnostics.py to meet the 400 logical-line parity limit, reusing an existing helper with explicit bytes concat. Phase A fresh quality gate: 8001 passed, four existing skips, 91.81% coverage after three scoped test-quality repairs; all applicable changed/full file-size, function and build CI subprocesses passed; The mandatory DocC subprocess returned exit 2 because Sources does not exist. Commit 266c366b was pushed before that failure was observed due to an incorrect applicability assumption; the operator subsequently explicitly waived DocC for this commit. The subprocess itself did not pass; no rollback or additional commit was performed.

- ✅ **Post-prompt analysis: quality-gate reporting commit [../analyses/analysis-post-prompt-analysis-quality-gate-reporting-commit-2026-10-10.md]** - COMPLETE (2026-10-10) - [Post-prompt analysis: quality-gate reporting commit](../analyses/analysis-post-prompt-analysis-quality-gate-reporting-commit-2026-10-10.md) — Session analysis for Post-prompt analysis: quality-gate reporting commit (2026-10-10); decisions and follow-ups recorded.

- ✅ **Live Context Occupancy Telemetry** - COMPLETE (2026-10-10) - Live harness context-window occupancy telemetry shipped: scripts/cortex-context-usage-statusline.sh tees statusline context_window usage (used = total_input+total_output, payload limit wins) into a project-scoped cache store (.cortex/.cache/session/context-usage.json) via atomic writes; session() health exposes ContextOccupancySummary as context_occupancy, distinct from spend/token_budget_status — UNAVAILABLE without a fresh harness snapshot (never an estimate), TTL-stale after 900s renders UNAVAILABLE; WARNING at 80% / CRITICAL at 95% suggestions name actual used/limit tokens with compress_memory_bank / session(operation='compact') hints. Host-captured Claude Code v2.1.274 statusline payload committed verbatim as fixture (schema pinned incl. null used_percentage/current_usage at session start). 27 new tests; focused suites 57 passed; review gate no_gaps.

- ✅ **Live Context Occupancy Telemetry session attribution** - COMPLETE (2026-10-10) - <!-- memory_type: status -->
Context-usage snapshots are per-host-session files; the reader attributes occupancy to exactly one TTL-fresh session_id, fails closed to UNAVAILABLE on concurrent-session ambiguity, and surfaces host_session_id. Six isolation tests; focused suites 63 passed; committed with the telemetry feature.

## Completed Work (2026-10-09)

- ✅ **Per-connection pipeline run ids for concurrent cortex pipelines** - COMPLETE (2026-10-09) - Pipeline run ids are now per-connection: an ownership registry (.cortex/.session/.pipeline-runs.json mapping run_id to owners[{pid,host}]) gates guarded adoption of dead-owned incomplete runs (TTL-fresh, no live foreign owner, experience-store incomplete, pipeline-scoped); ownership claims use a fail-closed lock (pipeline_claim_lock + PipelineClaimLockTimeout) and the full identity-resolution transaction is serialized by a process-local threading lock; unregistrable inherited ids switch to a fresh mint before any write; op_resume binds identity to the reported owner and never reports a run the process is not latched to (including legacy no-registry runs); the session brief hides live-sibling runs; init accepts an explicit resume_run_id under the same adoption guards. 22 regression tests (21 in tests/tools/test_pipeline_handoff_concurrent_runs.py, including real-subprocess concurrent init, 4-way contended adoption with a single winner, two-dead-run disambiguation, whole-op lock-refusal one-identity, and an 8-thread barrier race); focused suites 100 passed / 0 failed, pyright clean.

## Completed Work (2026-10-08)

- ✅ **Sibling session registry visibility fixed** - COMPLETE (2026-10-08) - <!-- memory_type: status -->
Agent identity (CORTEX_SESSION_ID, per-process) and pipeline identity (CORTEX_PIPELINE_SESSION_ID + marker, restart-durable) are now separate domains; registry mutations are atomic via read_modify_write_cache_json; session start auto-registers with heartbeat and stale entries (>24h) are hidden; deregister cleans file-state snapshots under the pipeline id. Two-process and 3-process barrier regressions cover visibility and lost updates.

## Completed Work (2026-10-07)

- **Summary (2026-10-07)** - 1 entries archived.

## Completed Work (2026-10-06)

- **Summary (2026-10-06)** - 4 entries archived.

## Completed Work (2026-09-17)

- **Summary (2026-09-17)** - 5 entries archived.

## Completed Work (2026-09-16)

- **Summary (2026-09-16)** - 2 entries archived.

## Completed Work (2026-09-08)

- **Summary (2026-09-08)** - 8 entries archived.

## Completed Work (2026-09-05)

- **Summary (2026-09-05)** - 1 entries archived.

## Completed Work (2026-08-31)

- **Summary (2026-08-31)** - 1 entries archived.

## Completed Work (2026-08-30)

- **Summary (2026-08-30)** - 1 entries archived.

## Completed Work (2026-08-28)

- **Summary (2026-08-28)** - 1 entries archived.

## Completed Work (2026-08-21)

- **Summary (2026-08-21)** - 1 entries archived.

## Completed Work (2026-08-18)

- **Summary (2026-08-18)** - 1 entries archived.

## Completed Work (2026-08-15)

- **Summary (2026-08-15)** - 1 entries archived.

## Completed Work (2026-08-08)

- **Summary (2026-08-08)** - 1 entries archived.

## Completed Work (2026-08-06)

- **Summary (2026-08-06)** - 1 entries archived.

## Completed Work (2026-08-02)

- **Summary (2026-08-02)** - 1 entries archived.

## Completed Work (2026-07-23)

- **Summary (2026-07-23)** - 1 entries archived.

## Completed Work (2026-07-22)

- **Summary (2026-07-22)** - 1 entries archived.

## Completed Work (2026-07-21)

- **Summary (2026-07-21)** - 1 entries archived.

## Completed Work (2026-07-20)

- **Summary (2026-07-20)** - 1 entries archived.

## Completed Work (2026-07-19)

- **Summary (2026-07-19)** - 1 entries archived.

## Completed Work (2026-06-30)

- **Summary (2026-06-30)** - 1 entries archived.

## Completed Work (2026-06-25)

- **Summary (2026-06-25)** - 1 entries archived.

## Completed Work (2026-06-24)

- **Summary (2026-06-24)** - 1 entries archived.

## Completed Work (2026-06-23)

- **Summary (2026-06-23)** - 1 entries archived.

## Completed Work (2026-05-08)

- **Summary (2026-05-08)** - 1 entries archived.

## Completed Work (2026-05-04)

- **Summary (2026-05-04)** - 1 entries archived.

## Completed Work (2026-05-03)

- **Summary (2026-05-03)** - 1 entries archived.

## Completed Work (2026-04-29)

- **Summary (2026-04-29)** - 1 entries archived.

## Completed Work (2026-04-27)

- **Summary (2026-04-27)** - 1 entries archived.

## Completed Work (2026-04-26)

- **Summary (2026-04-26)** - 1 entries archived.

## Completed Work (2026-04-25)

- **Summary (2026-04-25)** - 1 entries archived.

## Completed Work (2026-04-24)

- **Summary (2026-04-24)** - 1 entries archived.

## Completed Work (2026-04-23)

- **Summary (2026-04-23)** - 1 entries archived.

## Completed Work (2026-04-22)

- **Summary (2026-04-22)** - 1 entries archived.

## Completed Work (2026-04-20)

- **Summary (2026-04-20)** - 1 entries archived.

## Completed Work (2026-04-21)

- **Summary (2026-04-21)** - 1 entries archived.

## Completed Work (2026-04-19)

- **Summary (2026-04-19)** - 1 entries archived.

## Completed Work (2026-04-18)

- **Summary (2026-04-18)** - 1 entries archived.

## Completed Work (2026-04-17)

- **Summary (2026-04-17)** - 1 entries archived.

## Completed Work (2026-04-16)

- **Summary (2026-04-16)** - 1 entries archived.

## Completed Work (2026-04-15)

- **Summary (2026-04-15)** - 1 entries archived.

## Completed Work (2026-04-14)

- **Summary (2026-04-14)** - 1 entries archived.

## Completed Work (2026-04-12)

- **Summary (2026-04-12)** - 1 entries archived.

## Completed Work (2026-04-13)

- **Summary (2026-04-13)** - 1 entries archived.

## Completed Work (2026-04-11)

- **Summary (2026-04-11)** - 1 entries archived.

## Completed Work (2026-04-10)

- **Summary (2026-04-10)** - 1 entries archived.

## Completed Work (2026-04-09)

- **Summary (2026-04-09)** - 1 entries archived.

## Completed Work (2026-04-08)

- **Summary (2026-04-08)** - 1 entries archived.

## Completed Work (2026-04-07)

- **Summary (2026-04-07)** - 1 entries archived.

## Completed Work (2026-04-06)

- **Summary (2026-04-06)** - 1 entries archived.

## Completed Work (2026-04-04)

- **Summary (2026-04-04)** - 1 entries archived.

## Completed Work (2026-04-03)

- **Summary (2026-04-03)** - 1 entries archived.

## Completed Work (2026-04-02)

- **Summary (2026-04-02)** - 1 entries archived.

## Completed Work (2026-04-01)

- **Summary (2026-04-01)** - 1 entries archived.

## Completed Work (2026-03-31)

- **Summary (2026-03-31)** - 1 entries archived.

## Completed Work (2026-03-30)

- **Summary (2026-03-30)** - 1 entries archived.

## Completed Work (2026-03-29)

- **Summary (2026-03-29)** - 1 entries archived.

## Completed Work (2026-03-28)

- **Summary (2026-03-28)** - 1 entries archived.

## Completed Work (2026-03-27)

- **Summary (2026-03-27)** - 1 entries archived.

## Completed Work (2026-03-26)

- **Summary (2026-03-26)** - 1 entries archived.

## Completed Work (2026-03-25)

- **Summary (2026-03-25)** - 1 entries archived.

## Completed Work (2026-03-24)

- **Summary (2026-03-24)** - 1 entries archived.

## Completed Work (2026-03-23)

- **Summary (2026-03-23)** - 1 entries archived.

## Completed Work (2026-03-22)

- **Summary (2026-03-22)** - 1 entries archived.

## Completed Work (2026-03-21)

- **Summary (2026-03-21)** - 1 entries archived.

## Completed Work (2026-03-20)

- **Summary (2026-03-20)** - 1 entries archived.

## Completed Work (2026-03-16)

- **Summary (2026-03-16)** - 1 entries archived.

## Completed Work (2026-03-14)

- **Summary (2026-03-14)** - 1 entries archived.

## Completed Work (2026-03-13)

- **Summary (2026-03-13)** - 1 entries archived.

## Completed Work (2026-03-12)

- **Summary (2026-03-12)** - 1 entries archived.

## Completed Work (2026-03-11)

- **Summary (2026-03-11)** - 1 entries archived.

## Completed Work (2026-03-10)

- **Summary (2026-03-10)** - 1 entries archived.

## Completed Work (2026-03-09)

- **Summary (2026-03-09)** - 1 entries archived.

## Completed Work (2026-03-08)

- **Summary (2026-03-08)** - 1 entries archived.

## Completed Work (2026-03-07)

- **Summary (2026-03-07)** - 1 entries archived.

## Completed Work (2026-03-06)

- **Summary (2026-03-06)** - 1 entries archived.

## Completed Work (2026-03-05)

- **Summary (2026-03-05)** - 1 entries archived.

## Completed Work (2026-03-04)

- **Summary (2026-03-04)** - 1 entries archived.

## Completed Work (2026-03-03)

- **Summary (2026-03-03)** - 1 entries archived.

## Completed Work (2026-03-02)

- **Summary (2026-03-02)** - 1 entries archived.

## Completed Work (2026-03-01)

- **Summary (2026-03-01)** - 1 entries archived.

## Completed Work (2026-02-28)

- **Summary (2026-02-28)** - 1 entries archived.

## Completed Work (2026-02-27)

- **Summary (2026-02-27)** - 1 entries archived.

## Completed Work (2026-02-26)

- **Summary (2026-02-26)** - 1 entries archived.

## Completed Work (2026-02-25)

- **Summary (2026-02-25)** - 1 entries archived.

## Completed Work (2026-02-24)

- **Summary (2026-02-24)** - 1 entries archived.

## Completed Work (2026-02-23)

- **Summary (2026-02-23)** - 1 entries archived.

## Completed Work (2026-02-22)

- **Summary (2026-02-22)** - 1 entries archived.

## Completed Work (2026-02-21)

- **Summary (2026-02-21)** - 1 entries archived.

## Completed Work (2026-02-20)

- **Summary (2026-02-20)** - 1 entries archived.

## Completed Work (2026-02-19)

- **Summary (2026-02-19)** - 1 entries archived.

## Completed Work (2026-02-18)

- **Summary (2026-02-18)** - 1 entries archived.

## Completed Work (2026-02-17)

- **Summary (2026-02-17)** - 1 entries archived.

## Completed Work (2026-02-16)

- **Summary (2026-02-16)** - 1 entries archived.

## Completed Work (2026-02-13)

- **Summary (2026-02-13)** - 1 entries archived.

## Completed Work (2026-01-14)

- **Summary (2026-01-14)** - 1 entries archived.

## Completed Work (2026-02-12)

- **Summary (2026-02-12)** - 1 entries archived.

## Completed Work (2026-02-11)

- **Summary (2026-02-11)** - 1 entries archived.

## Completed Work (2026-02-10)

- **Summary (2026-02-10)** - 1 entries archived.

## Completed Work (2026-02-09)

- **Summary (2026-02-09)** - 1 entries archived.

## Completed Work (2026-02-07)

- **Summary (2026-02-07)** - 1 entries archived.

## Current Focus

Current work is tracked in [roadmap.md](roadmap.md): project review remediation, Steps 1–6 complete; Step 7 is next.

## Recent Changes

Plan frontmatter normalization (2026-08-30): `PlanExecutionMode` enum and `normalize_plan_slug`/`resolve_plan_status_token` helpers added to `artifact_graph.py`; new `plan_frontmatter_normalize.py` rewrites plan frontmatter to canonical schema and is wired into `pre_commit_fix_quality.py`'s memory-bank lint autofix; `prompts_registration.py` workflow-redirect branch extracted to `_try_workflow_redirect`.

All-or-nothing complete_plan validation (2026-08-28): `progress_entry` format check now runs before any write, alongside `date_str`, via `_reject_bad_inputs` in `completion.py`; previously a late rejection during archive left the roadmap and activeContext already mutated with no progress row.

Agent spec honesty guard (2026-08-21): new regression test `test_agent_spec_honesty_guards.py` blocks Synapse `claude-agents/*.md` specs from shipping pre-filled `"status":"passed"` handoff templates and requires the no-fabrication rule wherever an agent writes a gate result; `implement-code.md` granted `ReadMcpResourceTool`; Synapse submodule bumped to a77cf2c4.

PHP language keywords and rules category alias (2026-08-18): added a `php` bucket to language-keyword context detection (mirrored in `context_detector.py`, `config_defaults.py`, `_config.py`, and the generated JSON snapshots); `RulesLoader._resolve_category_alias` maps `generic` <-> `general` so Synapse's `general` category and Cortex's `generic` category both resolve.

RulesIndexer recursive .mdc discovery (2026-08-15): `find_rule_files` uses `rglob` (was one-level `iterdir` + `glob`) and the pattern set gained `*.mdc`, so nested Synapse rules are indexed; `build_synapse_manager` extracted as a sync helper in `factory_optimization.py` and wired into the rules manager in both `factory_optimization.py` and `container_optimization.py`.

Persistent Phase A fingerprinting (2026-08-08): `pre_commit_fingerprint_store.py` added for cross-process fingerprint persistence keyed by git HEAD; `compute_git_file_hash` now hashes file contents, not just names, so autofix-only content rewrites are no longer skipped.

PHP language/framework adapter support (2026-08-08): `php_adapter.py` and `php_parsing.py` added under `services/framework_adapters/`; PHP wired into `language_detector.py`, `language_quality_router.py`, `framework_adapters/detection.py`, `hook_templates.py`, and `core/constants.py`.

CodeGraph integration (2026-06-30): added `setup_codegraph` setup prompt with visibility gated on `memory_bank_initialized and not codegraph_configured`; `ProjectConfigStatus.codegraph_configured` checks `.cursor/mcp.json` and `.mcp.json`; `.codegraph/` added to `.gitignore`.

CI quality gate green (2026-06-23): synapse scripts fully typed (99 pyright errors resolved across 8 files); docs gate test uses concrete types instead of Any; test_phase3 and test_phase4 stale dates fixed.

Refactor in progress (2026-04-14): split `session/brief.py` and `optimization/handlers.py` into `brief_cap.py`, `brief_loaders.py`, `context_appenders.py`, and `context_loaders.py`; compatibility symbols in `handlers.py` were retained for existing tests while finishing structural debt cleanup.

Memory-bank guardrail (2026-04-01): when `roadmap_progress_consistency` fails, never create synthetic reconciliation/verification backlog entries. Only keep concrete, implementation-ready roadmap items tied to real deliverables.

Synapse sync timing (2026-03-28): submodule update runs when lazy prompts first register, after `resolve_project_root_async`, aligning sync with MCP roots (not only process CWD).

MCP startup Synapse sync (2026-03-29): dirty submodule worktrees are stashed around `git pull --ff-only origin main` inside `.cortex/synapse` (replacing superproject `git submodule update --init --recursive`); structured outcomes cover stash/push/pop edge cases; see AGENTS.md and `docs/guides/troubleshooting.md` MCP preflight.

Submodule hygiene for commits (2026-03-20): `pre_commit_submodule_guard` blocks Phase A when a submodule worktree is dirty or the gitlink is out of sync; covered by `test_pre_commit_submodule_guard.py` and pre-commit tool fixture patches.

Blocker (2026-02-09): Plan prompt and memory-bank-updater now mandate register_plan_in_roadmap for new plan entry to prevent roadmap corruption. Commit (2026-02-09): rules manager initialize mock, manage_file metadata test with usage-context patches; 3702 tests, 90.36% coverage.

## Next Steps

See [roadmap.md](roadmap.md).
