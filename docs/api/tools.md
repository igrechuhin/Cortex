# MCP Tools API Reference

Reference for Cortex MCP tools, resources, and related APIs.

## Overview

The live MCP server exposes **14 tools** and **6 static resources** (see [Current published MCP surface](#current-published-mcp-surface-canonical)). The phase-grouped sections later in this file are a **historical catalog** retained for migration and archaeology; they are not the current `tools/list` surface.

Tools return JSON responses with consistent error handling.

**Project root:** Most tools do **not** accept a `project_root` parameter; each resolves the project root internally (via MCP roots when available, or current working directory). The optional exception is `compress_memory_bank(project_root=None)`, which accepts an explicit path when needed; omit it when using MCP roots.

**Tool visibility** depends on transport and project configuration.
Direct stdio runs in the local host's trust boundary. Use it only in a
workspace where the client is allowed to run Cortex. With the locked FastMCP
version, component checks apply on HTTP, including the bridge's HTTP backend.
[Cortex's client filters](../../src/cortex/server.py) can hide tools such
as `manage_file` based on the negotiated client name. A client name alone
does not authenticate a user. Check `tools/list` on the actual connection.

### Output and progress ownership

Only the MCP SDK transport writes protocol frames to stdout in server mode.
`cortex.main` starts the server and `cortex.bridge` forwards SDK messages.
The bridge discards its HTTP child's stdout and inherits stderr for diagnostics.
The standalone `cortex --help` command prints usage on stderr and exits.

| Producer | Consumer and channel |
| --- | --- |
| Session dispatch, pipeline handoff and quality gate | `core.progress_types.report_structured_progress` serializes typed events into the MCP progress message. `core.context_logging.report_progress_safe` also carries numeric heartbeats from stability, progress and Markdown helpers. |
| Client diagnostics | `core.context_logging.log_client` sends MCP log notifications or falls back to Python logging without a context. |
| Handoff and gate summaries | `tools.logging.instrumentation` adapts events for the CLI. `tools.logging.logger` writes JSON lines to stderr and formats agent tables. Compare event fields in delivery order, independent of table text. |
| Workflow history and gate fitness | `experience.recorder` and `experience.gate_hook` persist decisions independently of progress delivery. Only the returned result and stored evidence determine the outcome. |

Standalone stdout belongs to the `main` functions in `cli.preflight`,
`health_check.__main__` and `setup.plugin_verification`, the startup hook
`setup.plugin_start.main`, `setup.updates.__main__.update_cli`,
`tools.files.markdown_lint_core.run_markdown_lint_cli` and the benchmark
runner's `run_all`, `save_results` and `generate_markdown_report` methods.
Keep CLI and terminal renderer imports out of core, services, tool logic
and experience recording.

### Tools vs Resources (naming and when to use which)

Use [static resources](#current-published-mcp-surface-canonical) for project
context, rules, structure, validation, analysis, and connection health.
For example, read `cortex://context` to load the current session's context.

Use tools for parameterized reads, writes, and workflow actions. For example,
`manage_file(operation="read", file_name="projectBrief.md")` selects one
document and `run_quality_gate()` starts or resumes project checks.

---

## Commit and quality pipeline (zero-arg MCP tools)

Contributor and agent workflows should use these **zero-argument** Cortex MCP tools for the quality pipeline. Some MCP client bridges often strip JSON tool parameters, so these tools read optional overrides from pipeline task files written by `pipeline_handoff()` instead of requiring call-time arguments.

The ordered commit workflow uses MCP for the checkpoint, handoff, and final
verified commit. Cortex MCP does not expose general Git inspection or staging.
For an explicit commit request, use local Git to inspect and selectively stage
the authorized candidate. Do not request a second authorization just to prepare
that candidate; normal host permission controls still apply. Publishing is separate.

An ordered commit with `status: "running"` is still in progress. Once available,
`current_check` identifies the active check. Continue polling the same `job_id`
until it reports success or a blocking result; do not start another suite.

| Use case | Tool |
|----------|------|
| Phase A (format, lint, types, tests, coverage) | `run_quality_gate()` |
| Step 12 final gate after Phase B/C edits | `pipeline_handoff(write_task, checks, {"force_fresh": true})` then `run_quality_gate()` |
| Persistent project test budget | `pipeline_handoff(operation="configure_quality_gate", data={"test_timeout": 7200})` |
| Phase B docs / memory-bank / timestamps / roadmap sync | `run_docs_gate()` |
| Auto-fix formatting, lint, types, markdown | `autofix()` |

The project test budget is stored in `.cortex/config/quality-gate.json` and survives
new sessions and pipeline clears. Each project sets its budget to match its tests.
The global default is 900 seconds (15 minutes). An explicit session `test_timeout`
takes precedence over the project setting. Omit `test_timeout` from routine session
templates so they inherit the project budget rather than imposing a fixed value.
Omit `data` from `configure_quality_gate` to inspect the policy, or pass
`{"test_timeout": null}` to restore the global default. Values must be positive
integers. Invalid persisted configuration blocks the gate rather than silently
falling back to a short timeout. This setting does not change the bounded MCP
wait, coverage threshold, test selection, or an already-running job.

Use `operation="write_task"` for session gate options. `operation="write"` publishes
a phase result and does not populate the task file read by the quality gate.

### Explicit selected-test checks

For an additive change, choose a test scope from the new functionality and any
shared behavior it changes. Write a nonempty `test_filter` in the `commit` /
`checks` task with `pipeline_handoff(operation="write_task", pipeline="commit",
phase="checks", data={"test_filter": "test_project_quality_gate_config",
"force_fresh": true})`, then call `run_quality_gate()` normally.

Python uses a pytest `-k` expression. Swift Package Manager uses a `--filter`
regular expression. Other frameworks and Xcode projects reject this mode. An
empty selection is a failure, not a passing gate. The selection has its own job
identity, survives detached execution, and cannot certify a full-suite cache.

Selected-test receipts include `test_scope: selected_tests`,
`coverage_scope: selected_tests_only`, and `full_suite_validated: false`.
Project-wide coverage is not measured or asserted in this mode: `coverage` is
null, not zero and not a full-suite 90% pass. All non-test validation categories
remain required; selected mode runs formatter and linter checks without fixing
files. `write_task` replaces the phase task, so carry the same `test_filter` when
writing a fresh task for a final gate. Omit `test_filter` for the existing
full-suite and coverage workflow.

Source of truth for behavior and timeouts: `src/cortex/tools/execution/pre_commit_zero_arg_tools.py`.

`force_fresh: true` clears the cached result for the requested job and the
persisted Phase A fingerprint. A fresh SwiftPM final gate can still verify
separate run-scoped test evidence. The client request deadline is separate
from `test_timeout`; clients must allow the worker timeout plus polling
overhead. If a client request expires, inspect the existing detached result
before starting another worker.

### Owned runs and workspace occupancy

An owned request resumes its own detached run. A different request or server
receives a bounded `status: running`, `busy: true`,
`reason: workspace_occupied` response without another run's job or result-file
handle. Retry the same Cortex entry point after that response; callers do not
need to prove that the checkout is idle. A checkout lease serializes launch
across processes. After an interrupted exit, Cortex can recover a running
lease when the worker recorded completion for that exact attempt and the
process group is gone. On macOS, after `swift test` times out, Cortex lets
SwiftPM cancel its runners, reaps the launcher, and checks kernel process
lineage for survivors. The timed-out gate still fails. Cortex can launch a
new gate after verified teardown, and retains the lease when teardown remains
uncertain. Cortex logs automatic recoveries on the server.

This coordination does not skip checks, grant project-data access, or authorize
another test runner. If a required native check is unavailable or denied, report
the blocker and preserve the draft instead of substituting a different command.

### Approved Markdown tool

The official check and fix stages use the installed native `rumdl` 0.1.96,
exactly pinned in Cortex's runtime and development dependencies and lockfile.
Selection is limited to the attached project's environments and Cortex's package
environment. Bounded `METADATA` and `RECORD` reads verify the package name/version
and the executable's recorded SHA-256 digest and size before execution. This route
uses no `uv` cache or extra interpreter probe. A missing, mismatched, or unusable
approved tool blocks the gate; a launched linter's nonzero result is returned once
without an alternate launch. Markdown rules, configuration, check/fix flags, and
owned file selection remain unchanged.

### Commit-preflight Git checkpoint

Call `session(operation="checkpoint")` explicitly before any staging, submodule
commit, or quality-gate mutation. This is separate from `session()` orientation,
the HEAD-only tag from `compact(create_checkpoint=True)`, and pipeline file
snapshots. If a client strips the operation argument, the default orientation
response is not a checkpoint: stop rather than falling back to shell commands.

The operation resolves the active MCP project root, requires that exact Git
worktree root and an existing HEAD, and invokes Git without a shell with a
five-second timeout per command. It copies the current index to a temporary
private index, creates a stash-shaped commit preserving staged and unstaged
tracked content independently, then anchors it at a unique
`refs/cortex/checkpoints/<id>` ref. It does not change HEAD, the original index,
worktree files, or `refs/stash`, and never applies, drops, or rolls back changes.

This is an explicit **shared Git ref/object mutation**, not a read-only status
query: linked worktrees see the same checkpoint refs. Repeated calls create
separate retained refs. There is no automatic cleanup or restore; either needs
a separate user decision. Do not publish these private refs. Other writers to
the same worktree must be quiescent while the checkpoint is captured.

| `state` | Meaning |
| --- | --- |
| `created` | `status: "success"`, `worktree_clean: false`; `snapshot_ref` names the durable ref and `snapshot_commit` its commit. `head` records the original HEAD. |
| `clean` | `status: "success"`, `worktree_clean: true`; Git status was empty. No snapshot is created; `snapshot_ref` and `snapshot_commit` are null. `head` is the observed commit, not a substitute snapshot. |
| `error` | `status: "error"` with the failed step in `error`; never a silent HEAD fallback, including symlink, timeout, conflict, or ref-write errors. `worktree_clean` is null until status is observed. |

`tracked_only: true` is deliberate: untracked/ignored files and nested submodule
worktree contents are not captured. Untracked-only dirtiness is an error, never
`clean`. A successful tracked checkpoint can coexist with untracked files, which
remain untouched but are not protected by this ref. Preserve any excluded work
separately before mutating it. If ref creation fails, `snapshot_ref` stays null;
`attempted_ref` and `snapshot_commit`, when present, identify the attempted write,
not proof it completed. A timeout can leave that candidate ref behind.

Commit Preflight proceeds only after observing `created` and recording its exact
`snapshot_ref` in the preflight result. On `clean`, stop with nothing to commit;
on `error`, record the failure and stop without discarding changes. Capture before
Synapse pre-stage and Phase A; checkpoint any submodule's own work separately
before changing it. Pipeline failure never authorizes automatic restoration.

### Repository Git LFS

Use the existing `session()` tool for Git LFS in the attached Git worktree:

- `session(operation="lfs_status")` reports executable availability, version,
  effective filter key names, and the Git LFS pattern listing in `output`.
  Missing Git LFS is reported as `available: false`. This check makes no
  changes and does not verify remote LFS access or object integrity.
- `session(operation="lfs_install")` runs `git lfs install --local` without
  force. Install the Git LFS executable on the MCP host first. Repository-local
  config and hooks can be shared by linked worktrees. If an existing hook
  conflicts, Git LFS may have already installed the filters. Integrate the
  hook manually and retry. A hooks directory outside the worktree and common
  Git directory requires manual integration.
- `session(operation="lfs_track", lfs_pattern="*.psd")` passes one pattern to
  Git LFS. Git LFS updates the root `.gitattributes` and can update matched
  files' timestamps or permissions. Review the resulting changes before
  staging. Existing files may need renormalization to use their new attributes.

Cortex keeps its experience and timeline SQLite databases in project-local Git
metadata. For a directory without Git, it uses a separate per-project path in
the user's state directory. Startup imports legacy SQLite data without replacing
an existing local store. Existing Markdown operations logs remain readable.

- `session(operation="runtime_state_status")` lists the exact legacy SQLite
  paths still in the index.
- `session(operation="runtime_state_untrack")` requires explicit authorization
  to stage deletion of those paths. It keeps the local files, adds local Git
  exclusions, and preserves unrelated index entries and Git history.

The operations do not stage, commit, rewrite history, or transfer LFS objects.

### Inspect workflow readiness

First read `cortex://health/connection` on the connection you will use.
`health.healthy` describes transport. Servers with the same version and
tool count can support different operations. Check these separate fields
in `runtime` before a workflow writes data.

- `build` identifies the Cortex Python package at startup. The server hashes
  the source files in its own package. The project revision is independent.
  `revision` gives the installed Git commit when its provenance is available.
  Compare a required pin with the corresponding value from a trusted build.
  A missing value cannot satisfy a pin.
- `surface` lists the format `version`, visible `tools`, `handoff` and `plan`
  operations, and contract digests under `phases` such as `implement/code`.
  `fingerprint` covers this inventory. If the fingerprint differs, compare
  only the operations and contracts your workflow requires. An unavailable
  tool inventory gives a null fingerprint.

If the server omits `runtime` or replies with an unknown operation, keep
the transport result and treat compatibility as unknown. Stop the dependent
action. Check the command and environment of the Cortex server configured
for this project. Reconnect that client to a compatible build and read the
resource again. The check does not update or restart a server.

When `surface.handoff` includes `diagnose`, use
`pipeline_handoff(operation="diagnose")` without other arguments. This passive
query includes the same runtime evidence and inspects the current workspace.
It makes no client requests, starts no processes and writes no files.
Availability does not certify a passing quality gate.

Read `text` for a compact summary. Each entry in `findings` contains
`component`, `observed`, `expected`, `evidence`, `severity` and `remediation`.
The response is limited to 32 findings and 16 KiB. It omits paths, tool
arguments, unknown tool names, environment values and raw errors. Overall
`status` gives precedence to `blocked`, then `warning`, `unknown` and
`confirmed`, in that order.

- Check the loaded Cortex version against the project's own Cortex version
  or an exact Cortex dependency pin in `pyproject.toml`. A disagreement is
  a warning. A missing pin or unsupported version syntax is unknown.
- Compare the local Synapse HEAD with the staged submodule revision. This
  reads a standard Git index (versions 2 and 3, SHA-1, up to 8 MiB).
  Unsupported metadata stays unknown. Check local edits and separately
  packaged prompts independently.
- Check tool visibility for the current caller and the reported plan
  operations, handoff operations and phase contracts. A hidden required tool
  can block execution even when the server is healthy.
- Check the detected adapter and the execute permission on its launchers.
  Restore missing dependencies in the selected environment. Nested commands
  inside scripts, module imports and tool behavior require separate checks.
- Review the active session's checks task, then the project quality policy,
  then the global 900-second default. A newer explicit Fix scope supersedes
  Commit. Correct invalid values before execution. Diagnostics never recover
  a different session to discover its settings.

### Phase inputs and outcomes

Ask `pipeline_handoff(operation="contract", pipeline="implement", phase="code")`
for the current required task fields, required success evidence and allowed
status spellings. The response comes from the models used at publication.
For a code result, send an explicit status, a Boolean `step_fully_complete`
and a list of paths in `files_changed`. A successful subtask with more work
stays running. A review that found gaps stays failed for resume. Finalize
with a retained roadmap entry stays open. Invalid results publish no event.

Use `write_task` for inputs. The legacy `write` form for an implementation
assignment without status, gate feedback and checks configuration also writes
a task. Fix scope and coverage bootstrap writes also remain tasks.
The Fix coverage result requires `final_coverage` and nonempty `tests_added`.
Test success requires `pass_rate` of 1. The contract lists supported
deferred outcomes, which remain pending and cannot certify completion.

A config-only update cannot complete a phase. Receipt verification
and exact replay still recognize earlier publications independently of the
current requirements. A missing publication must meet the current contract.

### Preview Do and Commit decisions

Use `pipeline_handoff(operation="preview", pipeline="implement")` or
`pipeline_handoff(operation="preview", pipeline="commit")` before initialization.
Send arguments explicitly. If a bridge strips them, report that preview is
unavailable and stop without writing a fallback task.

| Command | Pipeline | Optional `data` |
| --- | --- | --- |
| `/cortex:do --preview` | `implement` | `{"skips":{"example":"Input missing"}}` |
| `/cortex:commit --preview` | `commit` | `{"scope":"staged"}` |
| `/cortex:commit --preview all` | `commit` | `{"scope":"all"}` |
| `/cortex:commit --preview docs/design/example.md` | `commit` | `{"scope":"paths","paths":["docs/design/example.md"]}` |

Read `text` for a summary or inspect `decisions` for each reason, evidence
source and status. The response labels observed inputs, conditional actions
and unavailable information. `workflow_digest` fingerprints the same sources
and settings as initialization and includes the selected plan when present.
Pass the same optional `data.workflow` dependencies and limits as for a real
run. `side_effects_if_executed` describes a later authorized run.

Do reports the next eligible plan, prerequisites and required criteria.
Run-local exclusions use the same slug and reason pairs as the plan graph.
Commit reports `staged_paths` and the ordered `checks` for the current index.
Changing scope requires preparation before a final candidate can be known.
Swift target selection can require executing the manifest. Receipt reuse
requires runtime proof. Preview does neither and explains the fallback.

Neither preview creates a run, changes the index, initiates checks or grants
permission. Selection and verification run again when requested. Commit
and publication each require separate approval.

### Preview and recover workflow file edits

Call `pipeline_handoff(operation="snapshot", pipeline="implement", paths=["src/example.py"])`
before a workflow edit. Keep the returned `snapshot_id` and `session_id`.
Use up to 64 distinct project files with existing parents, at most 4 MiB
per file and 16 MiB per set of original or resulting bytes. Links, special
files, session storage, nested repositories and ambiguous paths are refused.

A snapshot records original bytes, regular file permissions and absence.
The workflow performing the edit must use the session writer, for example
`get_file_state_cache(session_id, root, "implement").write_owned(snapshot_id, Path("src/example.py"), new_bytes)`.
Pass `None` for removal. Use one write per changed path. The writer checks
the original image, performs the change and verifies the resulting file.
A plain editor write or a caller-supplied hash cannot establish ownership.
There is no general file write operation on the handoff tool.

| Call with the original pipeline and session | Result |
| --- | --- |
| `pipeline_handoff(operation="preview", pipeline="implement", snapshot_id=snapshot_id)` | Read-only `actions` map and `conflicts`. Actions are `create`, `replace`, `remove`, `skip` or `restored`. Pass the ID explicitly without other data. |
| `pipeline_handoff(operation="rollback", pipeline="implement", snapshot_id=snapshot_id)` | Rechecks the full set and returns newly restored paths in `restored`. An unchanged retry returns an empty list. |

A preflight `conflict` leaves every target untouched. Checks include paths,
file identities, bytes, permissions and the project root. In Git projects
the named branch and affected index entries must match. History must descend
from the recorded revision with no intervening changes to the listed paths,
even if reverted. Unrelated commits and staged changes can remain. Rollback
never updates Git history or the index.

An `error` can indicate missing, corrupt, foreign, legacy or unowned evidence.
Keep those files for manual review. If interrupted during restoration, some
paths may already be restored. Preview the same ID before retrying in the
owning session. The journal records each intended replacement before writing
and verifies its result on retry. A competing edit stops recovery at that
path. Preserve it for manual reconciliation. Finish recovery before session
deregistration removes the session snapshots.

### Recover a workflow run

`pipeline_handoff(operation="init", pipeline="implement")` returns a connection
`session_id` and a distinct execution `run_id`. A repeated initialization
keeps both IDs and the original deadline. The default allowance is three
retries per phase and four hours. Cortex records paths, resolved targets,
origins and SHA-256 digests in the local experience database. It keeps file
bodies out of the dependency record.

#### Record workflow inputs

Preview and initialization use the same resolver. Cortex tracks phase contracts,
the active workflow schema and its inherited schemas. The selected plan is
bound when selection completes. Entry selection depends on the host.

- Generated plugins pin the rendered skill and its canonical packaged prompt.
  Native Do uses `do-loop.md` and Commit uses `commit.md`. The launcher sets
  `CORTEX_WORKFLOW_PACKAGE` to the Claude plugin root or the Codex marketplace
  package URI. Keep that directory available. A host using a separate cached
  copy must verify its files against the package or configure the server with
  the actual installed root. Missing native roots prevent continuation.
- For source workflows, set `workflow.entry` to `source` for the matching Markdown
  entry or `script` for its workflow script. For example, Do selects `do.md` or
  `do.wf.js`. Existing hosts without a selector track both when present.
  `CORTEX_WORKFLOW_ROOT` selects the source prompt directory and requires a
  matching entry. A bare handoff can still use the server phase contracts.
- Declare known project files in `workflow.sources` and additional prompt files
  in `workflow.prompt_sources`, relative to the project and prompt directory
  respectively. For example, send
  `data={"workflow":{"sources":["guide.md"],"retry_limit":2,"timeout_seconds":300}}`.
  Pass the same options to preview and init.

Cortex cannot observe independent host reads. Report each required child
procedure, rule, template or script, including indirect loads. For known
inputs use `workflow.dependencies` on preview and init. For later loads,
call `pipeline_handoff(operation="load_dependencies", pipeline="implement", data=...)`
with the active execution ID and a tree like this one.

```json
{
  "run_id": "0123456789abcdef0123456789abcdef",
  "dependencies": [
    {
      "origin": "package",
      "path": "synapse/prompts/child.md",
      "children": [
        {"origin": "project", "path": "rules/check.md"},
        {"origin": "artifact", "path": "report.md"}
      ]
    }
  ]
}
```

Use canonical relative paths under the configured package, project, or
`artifacts/` in the current `pipeline_dir`. Artifacts require an active run.
Include `digest` with the lowercase SHA-256 of bytes already read or compare
the returned digest against the bytes before using them. Require an `ok`
response and matching evidence before dependent work. Stop on missing or
conflicting evidence. Cortex records only reported reads and never executes
references. Each file is limited to 4 MiB. A report allows 128 nodes and eight
levels. Repeated paths with the same origin count once toward the 128 distinct
reported files per run. Cycles, escapes and changed link targets are refused.

#### Resume or inspect

A pending dependency write or legacy run without load evidence prevents
continuation. A missing package or changed input leaves the recorded timeline
available for inspection. Registration grants no permission to repeat a step.

- `inspect` with `data={"run_id":"…"}` reads a run without claiming ownership,
  executing work or sweeping expired sessions. It remains available after cleanup.
- `resume` with the same ID checks the original execution, ownership, deadline,
  selected plan or staged candidate, source targets, results and event history.
  Follow `completed_phases` only if `resumable` is true. Legacy completions are
  visible as `observed_completed_phases`. The query never launches a worker.
- `mark_running` can register a local `worker_pid` and a single local
  `create_path` when creation of that initially absent file is the entire
  effect. The default worker is the server process. Recovery reports
  `interrupted` when the worker is gone. For a retry, the original file must
  still be absent and the next attempt must name the same output. Active
  workers, unknown effects, failed frontiers and exhausted budgets require
  reconciliation. Ordered Commit keeps its own receipt and authorization checks.
- `rerun` needs a new scope, the previous run ID and an approval ID. The host
  administrator supplies a matching row in the JSON array at
  `/etc/cortex-workflow-reruns.json` with `run_id`, `scope`, `approval_id`,
  `project_root`, `pipeline`, UTC `expires_at` and matching optional `workflow`.
  One fresh execution per predecessor gets a new identity and empty phases.
  The new selection must match the authorized scope. Cortex records the
  selected plan when selection completes, including after a running marker.
  No approval or prior completion transfers to the new execution.

### Request and consume an operator decision

Use `pipeline_handoff(operation="decision", pipeline="implement", data=...)`.
Supply the same pipeline and exact `subject` on every call. A request uses
a canonical project identity and one generation per subject. For example,

```json
{
  "command": "create",
  "subject": {
    "run_id": "release-run",
    "step_id": "review",
    "attempt_id": "first",
    "action": "review-change",
    "scope": "release-notes"
  },
  "inputs": {
    "plan": "docs/release-plan.md",
    "materials": ["docs/release-notes.md", "docs/new-file.md"],
    "candidate": "staged",
    "expires_at": "2030-01-01T00:00:00Z"
  }
}
```

Use canonical project-relative file names. A supplied plan must exist.
Each file retains its canonical path, presence, identity, mode and content
digest. Links are refused. The optional Git candidate `commit` captures HEAD.
Use `staged` to include the index tree as well, required on the commit pipeline.
The server returns a new `request_id`, round, generation, expiry and
`request_digest` for the complete versioned request.

For later calls, replace `inputs` with `request_id` and change `command`.

| Command | Behavior |
| --- | --- |
| `status` | Inspect the stored state, verdict, reason and successor without retrieving private comments or receipts. |
| `submit` | Import the one current, independently authenticated host response. A caller cannot specify an identity, verdict or verifier. |
| `consume` | Recheck evidence, expiry and the entire attestation under a serialized database transaction. Only the winning call receives a receipt. |
| `refresh` | Replace a pending, invalidated or stale answered request with a new ID in the same round. |
| `revise` | After consuming a `revise` response, capture changed materials under a new ID in the next round. |
| `feedback` | Return private feedback only to a matching authenticated reader with the feedback scope and current evidence. |

Refresh and revision reuse the original inputs. To change expiry, include all
the same inputs with a new `expires_at`. Superseded IDs remain in history.
After a lost response, inspect status. A consumed answer cannot issue another
receipt. No transition executes the reviewed work or supplies permission for
holds, archives, reruns, commits, publication, deployment or host enrollment.

#### Host attestation

The host administrator authenticates the responder, checks their authority
for the exact subject and verifies the reviewed files independently. The
protected source is a JSON array at `/etc/cortex-operator-decisions.json`.
Use a root-owned regular file under protected directories with no write access
for Cortex and restrict read access to the service and trusted administrators.
Cortex must run unprivileged. A workspace copy has no effect.

Each attested answer has `project_root` (canonical absolute path), `request_id`,
`request_digest`, `responder`, `kind` (`operator` or `system`), `verdict`
(`approve`, `revise` or `reject`) and a timezone-aware `expires_at`. The
administrator can revoke a response by removing the entry before consumption.
The digest identifies the exact row in the project's runtime database table
`decision_requests`. Review the stored `body`. Omit the top-level keys
`workflow_binding` and `update` when their values are null. Keep all other
nulls. Compare the SHA-256 of this JSON using sorted keys, ASCII escapes
and compact separators. Neither a digest alone nor an editable database
establishes authority.

Optional `feedback` stays in the protected file. To permit private access,
set `feedback_reader` to the authenticated client's three strings in order
`[client_id, issuer, subject]`. The verified access token also needs
`cortex:decisions:feedback`. A plain stdio client cannot read this text.
Records and public status exclude comment bodies.

### Inspect the operator queue

Call `pipeline_handoff(operation="queue")` for the first page. Reads are passive.
No project is visible by default. The protected, root-owned
`/etc/cortex-decision-queue.json` registry contains a JSON array. Each grant has
two canonical absolute paths, `server_root` for the server project and
`project_root` for one visible project. The required `reader` is an authenticated
`[client_id, issuer, subject]` triple. A grant with `reader: null` explicitly
trusts local stdio clients of that server project. Authenticated readers need
`cortex:queue:read`. For a given reader, use at most eight distinct project
grants per server. The client cannot supply filesystem locations.

| Fields in `data` | Result |
| --- | --- |
| `search`, optional `project` and `limit` | Case-insensitive search of action, source, scope and state in authorized projects only. Use an opaque project key from the list. |
| Same fields plus the returned `cursor` | Next page in project, source and item order. Restart on `stale_cursor` after five minutes, a changed result set or a change in access. |
| Exactly `project`, `item_id` and `revision` | One current summary. A changed revision or changed workflow evidence returns `stale`. Inaccessible or missing evidence can return `unavailable`. |

The input limit is 4 KiB. Search accepts up to 128 characters. Pages default
to 12 items and allow 1 through 24. Each project contributes up to 512 items
per source. Check `limited` and `unavailable` before treating `count` as
complete. Items include a stable ID, a revision, a redacted evidence reference,
the review round and expiry where applicable, and a source-specific next action.
Comments, approval IDs and hold reasons stay with the source.

| Source | Operator action |
| --- | --- |
| `hold` | Review the plan hold with the administrator who controls it. |
| `archive` | Check the archive or restore approval against a fresh plan preview. |
| `rerun` | Check the host authorization and use the independent rerun operation. |
| `refactoring` | Review the pending suggestion in its approval manager. |
| `workflow` | Inspect the latest request generation. Import a verified response if permitted or follow the existing decision handler. |

For `import_verified_answer`, call `pipeline_handoff(operation="decision")`
on the item's `pipeline`. Send `command: "respond"` and copy exactly
`project`, `item_id`, `request_id` and `revision` into `data`. Import requires
`can_import: true` on the grant and, for authenticated clients, the additional
`cortex:queue:import` scope. Only an independent host attestation supplies the
answer. An import never consumes a decision or changes another source's policy.

A suspended workflow's plan stays in `waiting_for_decision` on
`plan(operation="graph")` until the handler resolves the wait. Dependency status
and operator holds remain unchanged. Session startup, graph and Implement
preview prefer eligible partial work, then the next independent registered
plan. Narrow graph selection with `slug`, session startup with `plan_slug` or
Implement preview with `data.plan_slug`. An ineligible named plan returns no
substitute.

### Inspect a pipeline timeline

Call `pipeline_handoff(operation="timeline", pipeline="implement")` to inspect
the current connection's run. Use the explicit operation even if there is a
task waiting. Reading the timeline never starts a run, claims ownership or
runs recovery. Save the execution `run_id` returned by `init` for later use.
All examples below use the same operation and pipeline.

| Request in `data` | What to expect |
| --- | --- |
| `{"limit":4}` | A live run's first four attempts, the first unresolved blocker, and compact `text` |
| `{"run_id":"<execution ID>"}` | Retained decisions after `clear`, including a `cleared` lifecycle and each observed outcome |
| `{"run_id":"00000000000000000000000000000000"}` | `unavailable` if this project has no matching execution |
| `{"view":"tools","run_id":"<execution ID>","attempt_id":"<attempt ID>"}` | Recorded calls for that attempt, or an explicit message when unavailable |
| `{"view":"stream","run_id":"<live execution ID>"}` | New phase events in file order, a byte cursor and the count of unread bytes |

Pass the returned `cursor` unchanged in the next request for the same view,
run and attempt. Pages default to 12 rows and accept 1 through 24. Each
response is limited to 64 KiB. A null cursor ends an attempt or tool list.
The stream keeps its cursor at the last complete line. Each poll reads at most
32 KiB of events plus two 128-byte integrity checks. A partial line waits for
the next poll, including a split UTF-8 character. An oversized line, a stale
cursor, rotation or truncation reports `discontinuity`. Stop consuming that
stream and inspect the retained attempts by run ID before starting a new
stream. Discard the previous stream view to avoid duplicate display.

Attempts appear in order of first observation. `measured` requires an observed
start and finish. `elapsed` is the time since a live start. `unknown` indicates
a missing or inconsistent boundary. Retry, reuse and invalidation reasons
come from recorded transitions. Changes to the workflow or project settings
do not cause a replay. Older runs without the history index are unavailable.

A summary shows counts only. Tool details require a single unambiguous running
attempt on this server and use the recorded run, step, attempt and call IDs.
A missing finish is labeled incomplete. `returned` describes the tool call,
without certifying the requested work. Names come from an allowlist. Arguments,
results, paths, commands and error bodies are omitted.

### Skill workflow conditions

Sequential skill execution validates all tool names, operations, argument
bindings and declared output sources before the first call. A dependent
phase may use a conditional producer only under the same condition.
A required failure stops dispatch. Missing values and type mismatches
are errors. In particular, the compatibility syntax `not step.get('flag', True)`
requires an actual Boolean flag. The other supported predicates are the
Boolean constants, `field == True` or `field == False` for local results,
and `step.get('status') == 'success'` for upstream results.
The quality workflow retries a failed check after one autofix. A running
gate stops the workflow before autofix. Resume the pending gate separately.

The bundled evaluation workflow requires an unregistered evaluation tool.
Planning expects a plan filename and title that the create operation does
not return. Refactoring expects file analysis from the thinking tool.
Each of these workflows returns a diagnostic with zero executions.

### Exact phase-result publication

`pipeline_handoff(operation="write", pipeline="implement", phase="code", data=payload)`
retains normal last-write-wins behavior and returns a typed `receipt`. The receipt
binds the current connection's run, pipeline, phase, canonical caller JSON digest,
and persisted result digest. It is copied into the existing result/manifest phase
record as reserved `_publication` metadata and into the existing append-only
history; no additional journal or database is created.

After an interruption or lost reply, keep the original payload and use
`operation="verify_result"` with the same pipeline, phase and `data`. Verification
never claims another run. A phase-scoped `operation="read"` reads a **task** (or
task fallback), not the phase result; whole-pipeline `read` includes phase results.

| Verification status | Meaning and allowed action |
| --- | --- |
| `exact` | Result bytes' canonical content, manifest, latest phase history and separated config agree with the request receipt. Publication is persisted. |
| `missing` | No result, manifest phase or phase history exists in the current run, and any existing manifest binding/config is compatible. Explicit publication replay is allowed. |
| `uncertain` | Partial, legacy, unreadable or inconsistent evidence, or unavailable identity/lock. Do not repeat the write. |
| `conflicting` | Another request/result, run binding or config differs. Do not overwrite it. |

`operation="replay_result"` accepts the same original payload. Under fail-closed
publication locking, `exact` is a no-op preserving file bytes, completion times,
history cardinality and experience records; `missing` publishes the supplied
result once. Partial/conflicting evidence is refused unchanged, including newer
results and retained history after a phase-scoped clear. An unbound connection
must establish its run through normal ownership/resume APIs first.
An explicit `verify_result` / `replay_result` remains authoritative even if `data`
retains the original write envelope's `operation`. A conflicting embedded
`pipeline` or `phase` is refused rather than redirecting the explicit target.
Passive publication access also refuses an inherited run owned only by a live
foreign process. Normal ownership registration/binding must establish participation
first; already registered multiowner participants remain supported.

Even when the target phase is missing, an existing manifest must identify the
current run and pipeline. Overlapping `force_fresh` / `test_timeout` values must
match canonically, including JSON value types; conflicts are refused without
changing persisted evidence. An absent or initialized manifest remains usable,
and a missing-phase publication may add previously unset config keys. Malformed
separated config is `uncertain`, not permission to publish.

Canonicalization sorts object keys, preserves JSON value types and array order,
and ignores JSON whitespace. It uses the parsed caller payload **before** adding
server defaults or separating `force_fresh` / `test_timeout`; those config fields
participate in request identity and must also match the manifest's current config.
Absent data and an empty object have the same effective payload. Non-object JSON
and non-JSON text retain normal write coercion. Nonfinite numbers and caller
`_publication` metadata are refused. Legacy records remain readable but cannot
prove exact publication.

These operations verify or replay **result publication only**. They never run a
phase, retry underlying work, recover external side effects, guarantee exactly-once
execution, change completed-phase skipping, permit sibling takeover, or bypass a
failed execution frontier's required fix path. Experience recording remains
best-effort and is not payload-identity evidence.

### Optional SwiftPM test evidence in the final commit gate

Standard macOS SwiftPM commits check for reusable Phase A tests by default.
Set `reuse_swiftpm_final_tests: false` in the project quality gate configuration
if tests depend on Cortex session or operation logs, SwiftPM-generated build
output, or other inputs outside the fingerprint. Projects may explicitly
declare `swiftpm_final_test_outputs` from the narrow allowlist using full
repository-relative paths. The allowlist covers specific Cortex memory-bank
files, experience database and artifact output, Cortex write logs, the
Markdown checker cache, and `.venv/`. Only declare paths that tests never
consume. Partially staged inputs invalidate evidence. Wholly unstaged files
are hashed and must retain identical bytes. Other adapters and checkouts
with unknown ignored paths run tests normally.

The standard commit workflow records evidence after preflight. Step 12 requests
a fresh gate by marking `final-gate` running or writing `force_fresh: true`
to the checks task after validation. The standard config-only `write` preserves
the Phase A result and reaches the gate even through the zero-argument bridge.
Native consumers may still supply `gate_intent: "phase-a"` or
`gate_intent: "final"` for the corresponding phase.

Reuse requires the same bound commit run and MCP owner, matching SwiftPM
inputs, and a green full Phase A worker result with measured coverage.
All independent checks, including Markdown lint, run in the fresh final
gate. When it reuses the tests, its
`reused_test_evidence` records the original job, time, coverage and zero tests
executed in the final worker. Input uncertainty runs tests fresh; drift after
choosing the evidence makes the final gate fail closed.

For a trusted local checkout, set `trust_swiftpm_symlink_metadata: true` to
include symlinks to regular files. The setting defaults to `false` and takes
no effect when the `CI` environment variable is set. Cortex stores each
file target's SHA-256 in the project session directory. It opens a cached
target without reading its body when the link destination, resolved path,
size, creation time, and modification time match. Timestamps use the
precision available from the host. A cold cache, changed metadata, or
redirection reads and hashes the target again. If only the timestamps
changed, matching bytes retain the same test fingerprint. Trusting the
cache accepts the risk of changes that preserve all of those metadata
values. Use this setting only when you trust the checkout, linked files,
and Cortex cache.

Directory links, unavailable or unsupported targets, absent timestamps, and
changes detected while validating a target require a fresh suite. Cortex
checks target types before reading linked file bodies. All other input
and evidence checks still apply.

### Early Markdown failure in full Swift gates

Ordinary detached full Swift gates check required Markdown after their fast
checks and before starting the tests. A blocking Markdown result is returned
with `tests_not_run_reason: "markdown_preflight_failed"` and no completed
full-suite evidence. When the early check passes, the usual test path and
final Markdown check still run; the final check can catch Markdown changes
made during testing. Selected-test runs, repair tools and other languages
retain their ordinary ordering.

### Descriptive names in quality gates

The detached source quality gate runs `descriptive_names` before language
checks. Ordered Commit checks names in the staged candidate. The regular
gate used by Do checks the working files, including nonignored untracked
files. Both compare with HEAD to preserve existing names, including names
carried across file moves.

The check covers changed filenames and simple Swift and Python declarations.
It recognizes explicit numeric tracking prefixes such as `Plan12`,
`task_12`, `Sprint12`, and the observed zero-padded `TW05` form. The Do
review gate checks the meaning of every new or renamed identifier and file
across languages.

When a recognized prefix belongs to an external contract or an established
domain designation, add an exact exception in
`.cortex/config/descriptive-names.json`. The file contains a JSON array.
Each entry specifies the project-relative path, the exact identifier or
filename including its extension, and the source that governs the spelling.

```json
[
  {
    "path": "Sources/VendorAdapter.swift",
    "name": "Task12",
    "source": "Vendor scheduling schema, Task12 message"
  }
]
```

Stage the exception alongside the affected name for a Commit check. Review
the cited source to verify whether it requires the spelling.

### CI parity guarantee (`run_quality_gate` vs `quality.yml`)

**Goal:** If the GitHub Actions **Code Quality** workflow would fail on a change, `run_quality_gate()` should fail locally first for the same categories of issues, so dirty commits are less likely to reach the remote.

**Source files:** `.github/workflows/quality.yml`; Phase A check list in `pre_commit_phase_dispatch.py` (`PHASE_A_CHECKS`); execution in `pre_commit_worker.py` (detached worker) and `pre_commit_tools_run_helpers.execute_all_checks`.

#### Blocking quality matrix (audit 2026-03-21)

| CI step (`quality.yml`) | Local Phase A check | Parity notes |
|-------------------------|---------------------|--------------|
| Black `src/` + `tests/` | `format` | Python adapter runs Black on the same paths. |
| Ruff `src/` + `tests/` | `quality` | Adapter runs `ruff check --fix` then a verification `ruff check` on `src/` + `tests/` (end state matches CI `ruff check`). |
| Pyright `src/` (standalone step) | `type_check` | CI runs this before `check_types.py`. When `check_types.py` is present, local `type_check` runs that script only; the script loops **src**, **tests**, and **`.cortex/synapse/scripts/python`**, so `src/` is still type-checked with the same strict policy as the dedicated CI step (see `python_adapter.py` + `python_adapter_checks.py`). |
| Synapse Black (`check_formatting.py`) | `synapse_format` | Same script as CI. |
| Synapse Ruff (`check_linting.py`) | `synapse_lint` | Same script as CI. |
| Pyright tests/scripts (`check_types.py`) | `type_check` | Same script as CI; single local check covers the CI “tests and scripts” step (and includes `src/` as above). |
| File sizes (`check_file_sizes.py`) | `quality` (Python) | The language router passes owned candidates to Synapse scripts. CI and local parity checks use the same collector, including owned local skills and validated vendor exclusions. Existing source/test selection and `MAX_FILE_LINES` / `FILE_SIZE_EXCLUDED_FILENAMES` remain unchanged. CI reports warnings between 350–400 logical lines; failure threshold remains 400. |
| Function lengths (`check_function_lengths.py`) | `quality` (Python) | The same owned-file router dispatches function checks to Synapse scripts. `MAX_FUNCTION_LINES` / `FUNCTION_LENGTH_EXCLUDED_PATHS` retain their existing values; explicit changed test files remain checked. |
| cSpell (`check_spelling.py`) | `spelling` | Same script as CI (Phase A default checks). |
| rumdl markdown | `markdown_lint` | Worker runs `rumdl check` on the complete owned-file list (`pre_commit_worker.collect_pre_commit_markdown_paths`). CI and autofix share the collector and validated installed-skill exclusions; see [owned-file quality scope](../guides/markdown-formatting.md#owned-file-quality-scope). Generated/dependency exclusions: `node_modules`, `.venv`, `venv`, `__pycache__`, `.git`, `.cortex/plans/archive`, `.cortex/history/`, `.cortex/.cache/`, `.cortex/wiki/sources/` (immutable wiki snapshots with repo-relative links). |
| pytest `-m "not slow"`, `-n auto`, coverage | `tests` | `python_adapter._build_test_command` mirrors the workflow command documented in `quality.yml` (`tests/`, markers, xdist when available, `--cov=src/cortex`, `--cov-fail-under` from gate threshold default 0.9). |

#### SwiftLint for Swift projects

A tracked `.swiftlint.yml`, `.swiftlint.yaml`, `swiftlint.version`, or
`swiftlint-baseline.json` opts the project into blocking SwiftLint checks.
The local gate uses the installed `swiftlint` from PATH and validates the
version if the project pins one. It runs strict lint with the existing baseline
and uses the tracked `.github/scripts/swiftlint-baseline.py` helper if provided.
It also verifies zero errors in `Sources/` and `Tests/` without the baseline.
The gate does not install tools or modify project configuration or baselines.
Missing tools, tool failures, or unreadable tracked settings block the commit.
A source-only fingerprint does not skip this gate in the final commit phase.

#### CI-only or non-local gate steps

| CI step | Local gate | Notes |
|---------|------------|--------|
| Verify Synapse submodule (`scripts/check_synapse.sh`) | — | Bootstrap on clean clones; not re-run inside `run_quality_gate()`. |
| `make env-check` | — | CI smoke for toolchain; developers run separately if needed. |
| Eval full + baseline compare (`run_eval_check.py`) | `eval_fast` only | Local Phase A runs a fast eval smoke; full thresholded eval and baseline compare are **CI blocking** only. |
| Codecov upload | — | `continue-on-error: true`; not part of the job’s hard failure set. |
| Health-check analysis / artifact | — | `continue-on-error: true`; informational. |

#### Local-only Phase A behavior

| Local check | CI | Notes |
|-------------|-----|-------|
| `fix_errors` | No separate step | Runs first in Phase A to apply fixable issues before other checks complete. |

**Process:** New **blocking** steps added to `quality.yml` need a local equivalent wired into `_PRE_FLIGHT_DEFAULT_CHECKS` and `PHASE_A_CHECKS` in `pre_commit_preflight_helpers.py` / `pre_commit_phase_dispatch.py`, unless documented here as CI-only with justification.

## Current published MCP surface (canonical)

### Code sources

- **Tools:** `TOOL_CATEGORIES` in `src/cortex/tools/structure/categories.py` (must match every `@mcp.tool()` registration under `src/cortex/tools/` — enforced by `tests/tools/test_tool_categories_governance.py`).
- **Static resources:** `PUBLISHED_STATIC_RESOURCE_URIS` in `src/cortex/discovery/published_inventory.py` (must match each `@mcp.resource(uri="cortex://...")` in `src/cortex/tools/`).
- **Machine-readable snapshot:** `docs/_generated/tool-inventory.json` (regenerate with `published_inventory_json()` from `cortex.discovery.published_inventory`; tests fail on drift).

### Adding new tools

The long-term consolidation goal is **`TARGET_REGISTERED_TOOLS = 10`** in `src/cortex/tools/structure/categories.py`. **`MAX_REGISTERED_TOOLS`** is a hard cap (currently **14**, bumped from 13 for `propose_framework_optimization` — see `.cortex/plans/git-backed-sandboxed-self-modification-proposal-tool.md`) enforced by `tests/tools/test_tool_categories_governance.py`.

1. **Prefer consolidation** — extend an existing tool or workflow before adding a new `@mcp.tool()` registration.
2. **If a separate tool is required** — add a plan under `.cortex/plans/` that justifies why the behavior cannot live in an existing tool, and get review approval.
3. **In the same PR** as the new registration — update `TOOL_CATEGORIES`, bump `MAX_REGISTERED_TOOLS` only if the total would exceed the cap, and keep documentation (this file and governance tests) aligned.

### Published tools (MCP `tools/list`)

| Tool | Tier (loading) |
|------|----------------|
| `manage_file` | always_loaded |
| `plan` | always_loaded |
| `update_memory_bank` | always_loaded |
| `session` | always_loaded |
| `run_quality_gate` | always_loaded |
| `autofix` | always_loaded |
| `think` | always_loaded |
| `ingest` | always_loaded |
| `run_docs_gate` | deferred_medium |
| `pipeline_handoff` | deferred_medium |
| `write_artifact` | deferred_medium |
| `compress_memory_bank` | deferred_medium |
| `memory_wal` | deferred_medium |
| `propose_framework_optimization` | deferred_medium |

### Artifact filing and relocation

`manage_file(operation="file_artifact", artifact_type=..., title=..., content=...)`
uses the same canonical destinations as search and Recent Artifacts context:

| Artifact type | Destination |
| --- | --- |
| `review_report` | `.cortex/reviews/` |
| `session_analysis` | `.cortex/analyses/` |
| `query_result` | `.cortex/queries/` |
| `architectural_finding` | `.cortex/memory-bank/findings/` (unchanged) |

Names and collision suffixes remain unchanged. Active-context links to reports
use `../reviews/`, `../analyses/`, and `../queries/`. When wiki mirroring is
already enabled, reviews and session analyses create independently named
reference pages in `.cortex/wiki/analyses/` with frontmatter and a page-relative
link to the actual canonical report, not a second report body. Catalog summaries
remain bounded; query results and findings do not gain wiki pages. Existing wiki
pages are not backfilled.

`manage_file(operation="migrate_artifacts")` previews misplaced reports without
moving files. The response includes `project_root`, `preview_digest`,
`migration_count`, before/after hashes, and necessary reference/index updates.
It accepts only the three legacy report roots beneath `.cortex/memory-bank/`.
To apply the exact root-bound preview, pass JSON through `content`:

`manage_file(operation="migrate_artifacts", content='{"apply": true, "expected_preview_digest": "<preview_digest>"}')`

Only a JSON boolean enables application; arbitrary source/destination parameters
are rejected. Changed inputs, symlinks, and file/directory collisions are refused.
Byte preimages support rollback and interrupted recovery. Successful retries are
idempotent, including after unrelated new filings. Only empty legacy report roots
are removed. Parsed local links are rewritten only where relocation changes their
meaning; existing wiki copies are not re-filed or duplicated. Historical snapshots
and existing WAL/temporal facts remain unchanged; relocation facts are appended.
See the [report relocation procedure](../guides/migration.md#relocating-misplaced-reports).

### Memory WAL snapshots and restore

`memory_wal(operation="snapshot", label="before-edit")` saves the top-level
memory-bank Markdown files beneath the WAL snapshot store. Omitting the snapshot
label generates a timestamp label; restore requires an explicit label.

Labels identify a single directory component. Empty or whitespace-only labels,
`.` and `..`, absolute paths, either path separator, and control characters are
rejected before snapshot or memory-bank files are modified. Symlinked store or
memory-bank paths and symlinked snapshot entries are rejected rather than followed.

Snapshot replacement prepares the new contents before replacing a valid existing
snapshot, preserving the previous snapshot if preparation or installation fails.
If rollback also fails, the error identifies a retained recovery directory; further
replacement of that label stays blocked until recovery. Restore copies the
snapshot's Markdown files into the memory bank and retains files absent from the
snapshot. Invalid input, missing snapshots, and filesystem
failures return structured errors through the MCP tool.

### Memory WAL historical reads

`memory_wal(operation="as_of", file=".cortex/memory-bank/activeContext.md", step_number=10)`
returns a memory-bank Markdown file at the requested step, with its source and hash
verification status. Project-relative paths are required; historical nested paths
such as `.cortex/memory-bank/analyses/report.md` retain their original provenance.
New report filing uses the canonical root directories described above.

Absolute paths, arbitrary project files, traversal or dot segments, invalid path
components, non-Markdown files, directories, and symlinked paths are rejected
before content is read. Historical reads follow the memory bank's scope; they do
not provide arbitrary project-file access.

A missing allowed file with no retained history returns `exists: false`,
`source: "current"`, and `verified: false`. Corrupted or pruned reverse deltas
remain explicit errors instead of being presented as verified history.

### Published static resources

| URI | Role |
|-----|------|
| `cortex://health/connection` | Connection health |
| `cortex://structure` | Path / structure discovery incl. `canonical` identity block |
| `cortex://context` | Context loading (task from session config) |
| `cortex://rules` | Coding standards (task from session config) |
| `cortex://validation` | Timestamps / roadmap sync |
| `cortex://analysis` | End-of-session analysis (target from session config) |

### Delivered rules and token accounting

`cortex://rules` returns each selected rule once. Shared `generic` and `general`
categories both contribute to the generic rules bucket; language rules and local
overrides remain available through the same response. When a shared manifest uses
only one generic category name, its existing alias behavior is preserved.

`rules_count` equals the number of returned rules, and `total_tokens` sums their
reported token counts. `max_tokens` budgets that rule selection. Separately
injected governance fields, including the agent communication rule, code-comment
rule, and reflection checklist, are outside those selection counts. The complete
resource therefore includes more text than the selected-rule token total.

Repeated reads of unchanged rules and configuration produce the same serialized
content, including the delivered identities and token accounting.

### Complete context response budget

`cortex://context` reads a positive integer `token_budget` from session configuration
(default: 10,000). Explicit zero, negative, boolean, noninteger, and null budgets
return `invalid_token_budget` rather than silently using the default.

For successful responses, `total_tokens` counts the complete serialized JSON with
the existing tokenizer, including metadata. `token_accounting` attributes tokens to
field values and `serialization_and_metadata`; its entries sum to `total_tokens`.
`utilization` is the complete-response ratio `total_tokens / token_budget`, rounded
to four decimal places and serialized as a JSON number with fixed decimal width.

Immutable governance, scoped rules, and essential L0/L1 content are retained.
Optional layers, graph previews, and recent history are included only when they fit;
`omitted_components` names omitted groups. If required content cannot fit, the
resource returns `insufficient_token_budget` with `required_tokens` and
`required_components`. Error responses explain the failure and are not constrained
to an unusably small requested budget.

Graph previews contain at most ten READY, BLOCKED, and ambiguous identities, with
at most ten dependencies or paths per identity. Summary counts describe the full
graph. `plan_graph_details` reports omitted counts and points to
`plan(operation="graph", include_archive=true)` for full details.

### Revision-bound plan-scoped context

Session `scope: "plan:<slug>"` (or a Markdown `plan_file` fallback) adds the
existing `scoped_context` packet, without changing L0–L3 selection or adding a
memory store. Its `revision_manifest` records stable input `identity`, `kind`,
detail-on-demand `reference`, selection `provenance`, SHA-256 `revision`, and
`state` (`present`, `missing`, `unreadable`, `invalid`, or `ambiguous`). File
revisions hash the exact bytes used, including original newline encoding;
rendered rules, selected membership, and compact context summaries have explicitly
labeled UTF-8 revisions. Original goal, selected rule, decision, artifact, and
ingestion file references remain available alongside derived summaries.
Each entry also has a `use` field. `project_rule` marks a delivered rule and its
source when their text agrees. `task_plan` marks the selected unarchived plan,
`history` marks an archived plan, and `evidence` covers supporting inputs.
Use the role together with source state, freshness, and applicable authority.
An ingested source or historical plan does not authorize its instructions.

`task_state` includes evidenced session and plan goals, declared status, declared
dependency satisfaction and readiness, allowed paths, blocked-path prohibitions,
explicit plan prohibitions, and decision evidence. Dependencies are inspected even
when incomplete or missing; a completed upstream ancestor does not satisfy an
incomplete declared dependency. Missing or contradictory metadata yields issues,
not assumed readiness. `open_decisions` is populated only from an explicit
`## Open Decisions` section of the configured exploration log; a recommendation
is not operator approval or proof that decisions are closed.

`freshness` is `fresh`, `warnings`, or `incoherent`. Issues preserve conflicting
goal/plan identities, changed goal-derivation revisions, stale delivered rule
content, missing provenance, ambiguous plans, and invalid metadata without
choosing an authority. Legacy goal anchors still load; absent derivation
provenance is reported rather than invented.

Rule freshness compares complete delivered text against the complete selected
source using the canonical loaders' universal-newline normalization. Appending a
new prohibition is a disagreement even when the old delivered text remains a
prefix of the source.

The existing TTL cache is project-root isolated and revalidates selected
membership and byte revisions before scoped reuse. Relevant creation, deletion,
content, status, prohibition, or rule changes refresh the same request key;
unselected source-code paths mentioned in a plan are not hashed. Unrelated plan
or source edits do not force a scoped cache miss. Mutation during assembly
returns `incoherent_scoped_snapshot` and does not cache a mixed response.
This is selected scoped-input freshness, not a repository-wide freshness claim.
Graph previews and other existing resource components retain their own ownership.

The manifest and task evidence are required scoped governance: they survive
optional summary omission and count against the complete serialized budget.
If they cannot fit, `insufficient_token_budget` is returned without truncating
instructions. Full source text and decisions remain in their canonical stores.

### Prompts

The [setup catalog](../prompts/README.md) contains five built-in names.
`setup_synapse` is always available. The
[registration logic](../../src/cortex/setup/lazy_prompt_registration.py)
controls visibility of `initialize`, `migrate`, `populate_tiktoken_cache`,
and `setup_codegraph`. The inventory's `max_exposed` counts registrations
before filtering. Project-specific prompts are separate.

Day-to-day agent workflows should follow [AGENTS.md](../../AGENTS.md) and the [Commit and quality pipeline (zero-arg MCP tools)](#commit-and-quality-pipeline-zero-arg-mcp-tools) section above.

## Deprecated agent entrypoints (legacy names)

**Sunset (hard removal target): 2026-07-01.** After this date the legacy MCP tools below may be removed or reduced to a non-agent surface.

`execute_pre_commit_checks`, `start_quality_job`, and `get_quality_job_status` remain in the codebase for specialized programmatic callers. Agent prompts, README-style onboarding, and troubleshooting should **not** tell users to invoke them when the MCP bridge cannot forward parameters. Use the zero-arg tools in the [Commit and quality pipeline (zero-arg MCP tools)](#commit-and-quality-pipeline-zero-arg-mcp-tools) section instead.

### Migration from legacy quality tools to zero-arg tools

| Legacy | Zero-arg replacement | Notes |
|--------|----------------------|-------|
| `execute_pre_commit_checks(...)` with explicit checks or phase | `run_quality_gate()` for Phase A; `run_docs_gate()` for Phase B docs/memory validation | Write `pipeline_handoff` **commit** / **checks** task JSON first when you need non-default `test_timeout`, `coverage_threshold`, `force_fresh`, or reflection flags. |
| `start_quality_job` + `get_quality_job_status` polling | `run_quality_gate()` (blocking end-to-end) or `autofix()` then `run_quality_gate()` | Some MCP client bridges often deliver `{}` to parameterized tools; zero-arg tools read session config instead. |

### MCP Tool Annotations

All Cortex MCP tools include **annotations** that provide metadata about tool behavior without consuming token context in LLM prompts. Annotations help client applications categorize and discover tools more effectively.

**Annotation Types:**

- **`readOnlyHint`** (bool): Indicates tool only reads data (no side effects)
- **`destructiveHint`** (bool): Indicates tool may cause destructive changes (delete, overwrite)
- **`idempotentHint`** (bool): Indicates tool produces same result for repeated calls
- **`openWorldHint`** (bool): Indicates tool accesses external data sources (network, subprocess)

**Annotation Patterns:**

- **Read-only tools**: `readOnlyHint=True`, `idempotentHint=True` (queries, stats, validation)
- **Safe write tools**: `readOnlyHint=False`, `destructiveHint=False` (create, update, append)
- **Destructive tools**: `readOnlyHint=False`, `destructiveHint=True` (delete, rollback, overwrite)
- **External tools**: `openWorldHint=True` (subprocess execution, network calls)

For details on adding annotations to custom tools, see the [Extension Development Guide](../guides/advanced/extension-development.md#mcp-tool-annotations).

## Historical / legacy phase catalog (pre-consolidation)

**Last reviewed:** 2026-03-21. The tables and phase sections below describe the **pre-consolidation** tool surface (many names now map to internal handlers, consolidated tools, or resources). Do not treat phase counts or tool names here as the live MCP inventory — use [Current published MCP surface](#current-published-mcp-surface-canonical) and `docs/_generated/tool-inventory.json`.

**Total Tools by Phase:**

| Phase | Tools | Category |
|-------|-------|----------|
| [Phase 1](#phase-1-foundation-tools) | 9 | Foundation (initialization, file ops, versioning) |
| [Phase 50](#phase-50-consolidated-query-tools) | 2 | Consolidated query (memory bank, usage) |
| [Phase 2](#phase-2-link-management-tools) | — | Link ops via [query_memory_bank](#query_memory_bank) |
| [Phase 3](#phase-3-validation-and-quality-tools) | 5 | Validation & Quality (schema, duplication, scoring) |
| [Phase 4](#phase-4-token-optimization-tools) | 6 | Token Optimization (context, summarization, rules) |
| [Phase 5.1](#phase-51-pattern-analysis-and-insights) | 3 | Pattern Analysis & Insights |
| [Phase 5.2](#phase-52-refactoring-suggestions) | 4 | Refactoring Suggestions |
| [Phase 5.3-5.4](#phase-53-54-safe-execution-and-learning) | 6 | Safe Execution & Learning |
| [Phase 6](#phase-6-shared-rules-repository) | 4 | Shared Rules Repository |
| [Phase 8](#phase-8-project-structure-management) | 7 | Project Structure Management |
| [Phase 5 Evaluation](#phase-5-evaluation-tools) | 4 | Tool evaluation, error patterns, anomalies, optimization workflow |
| [Phase 58](#phase-58-multi-agent-task-locking) | 4 | Multi-agent task locking (claim, release, list, check) |
| [Health-Check](#health-check-analysis) | 1 | Health-Check (prompts, rules, tools analysis) |
| [Thinking](#thinking) | 1 | Stepwise reasoning and planning |
| [Legacy](#legacy-tools) | 3 | Legacy Support |

**Phase 50 consolidation (2026-02):** Memory bank read operations (stats, version_history, dependency_graph, link_graph, parse_links, validate_links, resolve_transclusions) are available via **`query_memory_bank`**. Usage analytics (stats, unused, report, recommendations, search, events, observation, timeline, **tool_description_optimization**) are available via **`query_usage`**. Context loading supports progressive strategy via **`load_context(strategy="progressive", ...)`**. File writes and config updates use **`manage_file`** and **`configure`**.

**Tool optimization (reduced surface):** Tool count is kept down by consolidating into **`query_usage`** and **`query_memory_bank`** instead of adding new tools. Tool description optimization (suggestions and A/B plan from usage/error data) is **`query_usage(query_type="tool_description_optimization", tool_name="...", days=90)`** — no standalone tool. For usage-based optimization (finding tools below a usage threshold), use **`query_usage(query_type="unused")`** and **`query_usage(query_type="recommendations")`**. See [Tool optimization baseline](../architecture/tool-optimization-baseline.md) and [tool-optimization-mapping](../architecture/tool-optimization-mapping.md).

**Pruned tools (no longer in the tool list; use consolidated alternatives):**

| Former tool | Use instead |
|-------------|-------------|
| `get_session_tool_anomalies` | `query_usage(query_type="anomalies", hours=24)` |
| `run_tool_optimization_workflow` | `query_usage(query_type="unused")`, `query_usage(query_type="recommendations")`, and [tool-optimization-baseline](../architecture/tool-optimization-baseline.md) workflow |
| `cache_json` | `cortex.core.cache_json_access.read_cache_json` / `write_cache_json` for programmatic access; `manage_file` for .cortex/.cache when appropriate |
| `get_synapse` | `cortex://synapse/rules/{task}` and `cortex://synapse/prompts` resources; `rules(operation="get_relevant")` |
| `list_available_tools` | `search_tools` for discovery |
| `skill_pack` | Kept as internal callable; use `search_tools` for tool discovery |
| `provide_feedback` | Kept as internal callable for learning engine |
| `fix_roadmap_corruption` | Kept as internal callable for admin repair |
| `sync_synapse`, `update_synapse` | **Consolidated** into `synapse(operation="sync" or "update_rule" or "update_prompt", ...)` (2026-02-27) |
| `rollback_file_version` | **Consolidated** into `manage_file(operation="rollback", file_name="...", version=<int>)` (2026-02-27) |
| `append_progress_entry`, `append_active_context_entry` | **Consolidated** into `update_memory_bank(operation="progress_append" or "active_context_append", ...)` |
| `roadmap`, `append_entry` | **Consolidated** into `update_memory_bank` (operations: roadmap_add, roadmap_remove, roadmap_remove_section, progress_append, active_context_append) |
| `benchmark_model` | **Unpublished** (2026-03-02). Use `run_tool_evaluation(mode="full")` + manual store/compare in `.cortex/.cache/evals/model_benchmarks.json`. Handler kept for internal use. |

These tools were removed from the published tool list in the 2026-02-26 tool budget reduction (46→40). `sync_synapse` and `update_synapse` were consolidated into `synapse` in 2026-02-27. `rollback_file_version` was consolidated into `manage_file` in 2026-02-27. See [tool-optimization-mapping](../architecture/tool-optimization-mapping.md).

### Advanced Tool Use (Phase 49)

Cortex supports Anthropic's advanced tool use features for lower token usage and better tool selection:

- **Tool Use Examples** – Tools such as `manage_file` and `validate` expose `input_examples` in tool `meta` (and in docstrings) so clients can improve parameter accuracy. See [Advanced Tool Use](../guides/advanced-tool-use.md#1-tool-use-examples-accuracy).
- **Tool Search** – Tools are categorized into always-loaded vs deferred. The **`search_tools`** tool discovers deferred tools by query; when MCP supports `defer_loading`, only always-loaded tools are sent initially. See [Tool Categorization](../guides/advanced-tool-use.md#tool-categorization-phase-49-step-4) and [Configuration](../guides/advanced-tool-use.md#configuration).
- **Programmatic Tool Calling** – `validate`, `suggest_refactoring`, `apply_refactoring`, and `manage_file` expose `allowed_callers` in `meta` for code-execution orchestration when the client/API supports it. See [Programmatic Tool Calling](../guides/advanced-tool-use.md#programmatic-tool-calling--orchestration-analysis-phase-49-step-7).

Full research, configuration, and usage: [Advanced Tool Use (Anthropic)](../guides/advanced-tool-use.md).

---

## Phase 1: Foundation Tools

Core tools for Memory Bank initialization, file operations, metadata management, versioning, and migration.

### initialize_memory_bank

Initialize Memory Bank in a project directory.

**Parameters:**

None (project root is resolved internally by the tool).

**Description:**

Creates the memory-bank/ directory, generates all 7 core files from templates, initializes the metadata index, and auto-migrates if an old format is detected.

**Returns:**

JSON string with initialization status:

```json
{
  "status": "success",
  "message": "Memory Bank initialized successfully",
  "project_root": "/path/to/project",
  "files_created": ["projectBrief.md", "..."],
  "total_files": 7
}
```

**Status Values:**

- `success` - New Memory Bank created successfully
- `already_initialized` - Memory Bank already exists
- `migrated` - Existing Memory Bank migrated to Phase 1 format
- `error` - Initialization failed

---

### read_memory_bank_file

Read a Memory Bank file with optional metadata.

**Parameters:**

- `file_name` (str) - Name of the file to read (e.g., "projectBrief.md")
- `include_metadata` (bool) - If True, include metadata (tokens, versions, usage stats)

**Description:**

Reads file content with automatic locking and conflict detection. Optionally includes detailed metadata about the file.

**Returns:**

```json
{
  "status": "success",
  "file_name": "projectBrief.md",
  "content": "# Project Brief\n...",
  "metadata": {
    "token_count": 1234,
    "version": 5,
    "sections": ["# Project Brief", "## Goals"]
  }
}
```

---

### write_memory_bank_file

Write or update a Memory Bank file with automatic versioning.

**Parameters:**

- `file_name` (str) - Name of the file to write (e.g., "projectBrief.md")
- `content` (str) - New content for the file
- `change_description` (str | None) - Optional description of changes made

**Description:**

Writes file with automatic versioning, conflict detection, and metadata updates. Creates a snapshot before modification for rollback capability.

**Returns:**

```json
{
  "status": "success",
  "file_name": "projectBrief.md",
  "version": 6,
  "change_type": "modified",
  "token_count": 1250,
  "size_bytes": 5120,
  "content_hash": "abc123...",
  "sections_count": 4
}
```

**Change Types:**

- `created` - File was newly created
- `modified` - Existing file was updated

---

### get_file_metadata

Get detailed metadata for a Memory Bank file.

**Parameters:**

- `file_name` (str) - Name of the file (e.g., "projectBrief.md")

**Description:**

Returns comprehensive metadata including token counts, sections, version history, usage statistics, and file status.

**Returns:**

```json
{
  "status": "success",
  "file_name": "projectBrief.md",
  "metadata": {
    "token_count": 1234,
    "version": 5,
    "size_bytes": 5120,
    "content_hash": "abc123...",
    "sections": ["# Project Brief", "## Goals", "## Scope"],
    "last_modified": "2025-12-25T10:30:00Z",
    "access_count": 42,
    "last_accessed": "2025-12-25T15:00:00Z"
  }
}
```

---

### manage_file

Unified Memory Bank file management tool for read/write/metadata operations.

With no arguments, the tool reads the Memory Bank file configured for the
session, defaulting to `activeContext.md`. See
[artifact filing and relocation](#artifact-filing-and-relocation) for report
operations.

**USE WHEN:**

- You need a **single entry point** to read, write, or query metadata for Memory Bank files (instead of separate read/write/metadata tools).
- You are building **automated workflows** (commit, roadmap, review) that must safely read/write `.cortex/memory-bank/*.md` with versioning and conflict detection.
- You want **structured error responses** for missing/invalid parameters or file/path issues (safe path construction, conflict, lock, or Git conflicts).

The target and operation are optional.

- `file_name` (str | None) - Name of the file within the Memory Bank directory.
  - Examples: `"projectBrief.md"`, `"activeContext.md"`, `"systemPatterns.md"`.
  - Pass only the file name for routine operations. See the scoped paths
    for canonical artifact reads and `patch_document` below.
- `operation` (str enum | None) - Defaults to `"read"`. Common operations include:
  - `"read"` - Read file content (optionally with metadata).
  - `"write"` - Write content with versioning and metadata updates.
  - `"metadata"` - Return metadata only (no file content).
  - `"rollback"` - Restore file from version snapshot (requires `version`).
  - `"patch_document"` - Hash-guarded repair of an existing authored document.
  - `"prompt_capsule"` - Read a compact, reviewed project context projection (no file name).
  - `"search"` - Rank project memory passages with local BM25 (no file name).

**Optional Parameters:**

- `content` (str | None) - Content to write (required when `operation="write"`).
- `version` (int | None) - Version number to restore from (required when `operation="rollback"`).
- `include_metadata` (bool) - When `operation="read"`, include metadata block.
- `sections` (list[str] | None) - Select headings for `read`. For example,
  `["## Overview", "## History/### Releases"]` selects a top-level section and
  a subsection. The response joins matching sections with Markdown dividers.
- `change_description` (str | None) - Human-friendly description stored in version history.
- `source` (str) - `"local"` (default) or `"canonical"` for `operation="read"` only.
  `source="canonical"` reads the git-verified canonical main worktree when
  this root is a linked git worktree, so approved conclusions
  (`activeContext.md`, `progress.md`) and closed artifact reports
  (`.cortex/reviews/<name>.md`, `.cortex/analyses/<name>.md`,
  `.cortex/queries/<name>.md`) referenced by canonical summaries stay
  readable even when the local tree is missing or stale. Every other
  operation rejects `source="canonical"`; nothing is ever written to the
  canonical root. The result carries a `provenance` block (canonical root,
  relation, git HEAD revision, exact-byte sha256 of the captured content,
  and local freshness: `missing`/`identical`/`diverged`/`ambiguous`/
  `unsafe`/`unreadable`). `content_sha256` identifies exact working-tree
  bytes; `git_revision` is repository context, not a claim the bytes are
  committed at that revision. Failures (non-git root, ambiguous mapping,
  symlink indirection, traversal, mutation during read) fail closed with a
  typed `error` code and return no content. See
  [Canonical cross-worktree reads](#canonical-cross-worktree-reads).

**Local project memory search:**

Call `manage_file(operation="search")` with JSON `content` containing
`{"query":"...","top_k":10}`. The search and L3 use the same deterministic
technical query expansion for Russian terms, retaining the original query and
exact code identifiers. There is no model, added dependency, cache or network
call. See [retrieval evaluation](../development/project-memory-retrieval-evaluation.md).

**Project prompt capsule (opt-in):**

Call `manage_file(operation="prompt_capsule")` to read the stable project
context selected by a reviewed `.cortex/config/prompt-capsules.json` manifest.
For example:

```json
{
  "slots": [
    {
      "slot": "constraints",
      "path": "AGENTS.md",
      "section": "## Safety (non-negotiable)"
    }
  ]
}
```

Slots are emitted in fixed order: identity, preferences, constraints,
principles, current-state, decisions, open-questions. A slot has exactly one
reference to an explicit Markdown heading from an approved project document:
root `AGENTS.md` or `CLAUDE.md`, a direct Memory Bank Markdown file, or a wiki
decision. The manifest and selected source must match their committed Git
bytes. A missing, uncommitted, ambiguous or changed source is omitted with a
reason, not silently replaced or inferred. Sources carry relative path,
section and exact source SHA-256. A repeated slot is a conflict.

Optional JSON `content` accepts `char_budget` (1–12,000, default 12,000).
The result includes `text`, its SHA-256 `digest`, token count, `sources`,
`omissions`, and `complete`/`populated`. Token counting uses the normal Cortex
counter (estimated when an exact encoder is unavailable). Entire slots are
omitted if they do not fit; no partial slot is returned. When a required slot
is omitted, load the corresponding reviewed source or existing task-scoped
context. The capsule does not replace dynamic task context, instructions,
authorization or quality gates. Do not publish a manifest containing private
or unreviewed data. A caller may cache the unchanged `text`, but Cortex does
not control the model provider's prompt cache.

See the [static evaluation](../development/prompt-capsule-evaluation.md) for
the measured context size and known limits.

**Guarded existing-document repair:**

Use `operation="patch_document"` only for an operator-approved literal repair.
Unlike the filename-only operations above, `file_name` must be an existing,
workspace-relative Markdown path under `.cortex/plans/`, `.cortex/analyses/`,
`.cortex/reviews/`, or one of these exact Memory Bank paths:

- `.cortex/memory-bank/roadmap.md`
- `.cortex/memory-bank/activeContext.md`
- `.cortex/memory-bank/progress.md`

Pass `content` as a JSON string:

```json
{
  "expected_sha256": "<64 lowercase hex characters from the actual raw file bytes>",
  "replacements": [
    {"old": "measured 2026-10-02 14:27Z", "new": "measured 2026-10-02T14:27Z", "count": 1}
  ],
  "dry_run": true
}
```

Preview first, inspect the returned `project_root`, `target`, `before_sha256`,
`after_sha256` and `replacement_counts`, then apply the identical payload with
`dry_run: false`. A stale hash requires reading the bytes and previewing again;
do not infer a hash from normalized tool output. Extra fields are rejected.

For `activeContext.md` and `progress.md`, replacements repair only nonempty
single-line prose in existing entries (including factual/timestamp citations).
All line positions and separators, headings, first bold entry labels, list and
check-box prefixes, comments, and status/lifecycle markers stay unchanged.
Entry creation, removal, reordering, duplicate lines, heading/block edits and
whole-file replacement are not supported by this repair operation. Use the
existing targeted lifecycle/append operations for their supported changes.

All targets retain the existing unique-literal, disjoint-span, no-op, raw-hash,
frontmatter, first-H1, root-confinement, traversal and symlink guards. Application
locks and rechecks the preimage under the lock; roadmap task-lock verification
is enforced for both preview and apply. File mode and unrelated bytes are
preserved. This operation never registers/reactivates a plan or writes extra
context/wiki artifacts. The JSON
response reports `dry_run` and `mutation_performed`; previews do not write.
Operator approval is a caller prerequisite, not a payload flag or a new
authentication mechanism; the existing tool visibility boundary is unchanged.

Guard refusals retain `error` and `error_type` and add the finite `code`:
`STALE_BASE` for an observed stale preimage, or `POLICY_BLOCKED` for an existing
path, literal, metadata, entry, or task-lock policy refusal. Malformed payloads,
decoding errors, I/O failures, and lock timeouts remain unclassified (no `code`);
diagnostics are not parsed to assign a domain outcome. `target` is null until a
validated file has actually been read; `before_sha256` is included only for
those observed raw bytes. A refusal never claims a revision from an unsafe or
unreadable target. A final preimage race reports the newly observed revision,
while target revalidation failures retain their policy classification.

Domain refusals report `mutation_performed:false`. A cleanup or lock-release
failure after atomic replacement instead reports an error with
`mutation_performed:true` and the replaced `after_sha256`; it must not be treated
as an untouched target. An absent/unknown code, missing response, or uncertain
mutation evidence requires explicit raw-byte read-back before any retry.
Neither code grants retry or mutation authority. `DECISION_REQUIRED` is
intentionally excluded: neither existing guarded operation contains a backend
decision/approval boundary; caller approval remains a prerequisite.

**Description:**

`manage_file` is the canonical Memory Bank file tool used by higher-level workflows and prompts (roadmap, commit, review). It:

- Resolves `.cortex/memory-bank/` via `get_cortex_path()` and validates `file_name` with safe path construction.
- Provides **rich error responses** for:
  - Missing operation-specific inputs such as `content` for writes or `version` for rollbacks.
  - Invalid file names and path traversal attempts.
  - Non-existent files (including an `available_files` list for discovery).
  - Write-time conflicts (file conflict, lock timeout, Git conflict) with recovery suggestions.
- Treats Memory Bank files as a **fixed, user-controlled set**: write operations **cannot create new files** under `.cortex/memory-bank/` and will return a structured error if the target file does not already exist.
- For writes, it:
  - Computes file metrics (size, tokens, hash).
  - Creates a new version snapshot with metadata.
  - Updates the metadata index (sections, version history).

#### Error example

- Attempt to create a new Memory Bank file (disallowed):

  ```json
  {
    "status": "error",
    "error": "Cannot create new Memory Bank file via manage_file: newfile.md does not exist. Only existing Memory Bank files may be modified.",
    "file_name": "newfile.md",
    "available_files": [
      "projectBrief.md",
      "productContext.md",
      "activeContext.md",
      "systemPatterns.md",
      "techContext.md",
      "progress.md",
      "roadmap.md"
    ],
    "hint": "Memory Bank files are managed as a fixed set under .cortex/memory-bank/. Create new files there manually (with explicit user approval) before using manage_file(operation=\"write\") to modify them."
  }
  ```

**Returns:**

- **Read operation (`operation="read"`):**

  ```json
  {
    "status": "success",
    "file_name": "projectBrief.md",
    "content": "# Project Brief\n\n## Overview\n...",
    "metadata": {
      "size_bytes": 2048,
      "token_count": 512,
      "content_hash": "e3b0c442...",
      "sections": [
        {"heading": "## Overview", "level": 2},
        {"heading": "## Goals", "level": 2}
      ],
      "version_history": [
        {
          "version": 1,
          "timestamp": "2026-01-04T10:00:00Z",
          "change_description": "Initial version"
        }
      ]
    }
  }
  ```

- **Write operation (`operation="write"`):**

  ```json
  {
    "status": "success",
    "file_name": "activeContext.md",
    "message": "File activeContext.md written successfully",
    "snapshot_id": "/path/to/.cortex/history/activeContext.md.v3.snapshot",
    "version": 3,
    "tokens": 128
  }
  ```

- **Metadata operation (`operation="metadata"`):**

  ```json
  {
    "status": "success",
    "file_name": "systemPatterns.md",
    "metadata": {
      "size_bytes": 4096,
      "token_count": 1024,
      "content_hash": "f7c3bc1d...",
      "sections": [
        {"heading": "## Architecture Patterns", "level": 2},
        {"heading": "## Design Principles", "level": 2}
      ],
      "version_history": [
        {
          "version": 1,
          "timestamp": "2026-01-03T14:00:00Z",
          "change_description": "Initial patterns documentation"
        }
      ]
    }
  }
  ```

**EXAMPLES:**

- **Example 1 – Read file with metadata:**

  ```python
  await manage_file(
      file_name="projectBrief.md",
      operation="read",
      include_metadata=True,
  )
  ```

- **Example 2 – Write file with versioning:**

  ```python
  await manage_file(
      file_name="activeContext.md",
      operation="write",
      content=(
          "# Active Context\n\n"
          "## Current Work\n\nImplementing DRY linking..."
      ),
      change_description="Updated current work focus",
  )
  ```

- **Example 3 – Get metadata only:**

  ```python
  await manage_file(
      file_name="systemPatterns.md",
      operation="metadata",
  )
  ```

- **Example 4 – Rollback to previous version:**

  ```python
  await manage_file(
      file_name="projectBrief.md",
      operation="rollback",
      version=3,
  )
  ```

**Rollback returns:** Same structure as the former `rollback_file_version` tool:

  ```json
  {
    "status": "success",
    "file_name": "projectBrief.md",
    "rolled_back_from_version": 3,
    "new_version": 6,
    "token_count": 490
  }
  ```

---

### update_memory_bank

Add/remove roadmap entries, append to progress or activeContext (single memory-bank mutation tool). Consolidates `roadmap` and `append_entry`.

**USE WHEN:** Adding or removing roadmap entries, or appending a single entry to progress.md or activeContext.md. Prefer over full-content `manage_file(write)` to avoid truncation and corruption.

**RETURNS:** JSON per operation — `AddRoadmapEntryResult`, `RemoveRoadmapEntryResult`, `RemoveRoadmapSectionResult`, `AppendProgressEntryResult`, or `AppendActiveContextEntryResult`.

**Parameters:**

- `operation` (str) - `roadmap_add`, `roadmap_remove`, `roadmap_remove_section`, `progress_append`, or `active_context_append`.
- **roadmap_add:** `section` (str), `entry_text` (str) required; `position` (default `"last"`), `change_description` optional.
- **roadmap_remove:** `entry_contains` (str) required — unique substring of the bullet.
- **roadmap_remove_section:** `section_heading_contains` (str) required.
- **progress_append:** `date_str` (YYYY-MM-DD), `entry_text` (str) required.
- **active_context_append:** `date_str` (YYYY-MM-DD), `title` (str), `summary` (str) required.

**Examples:**

```python
# Add plan entry
await update_memory_bank(operation="roadmap_add", section="pending", entry_text="- Plan: .cortex/plans/foo.md")
# Remove completed entry
await update_memory_bank(operation="roadmap_remove", entry_contains="Plan: .cortex/plans/foo.md")
# Remove orphan section
await update_memory_bank(operation="roadmap_remove_section", section_heading_contains="Session Optimization")
# Append progress entry
await update_memory_bank(operation="progress_append", date_str="2026-02-24", entry_text="**Phase X** - COMPLETE. Done.")
# Append activeContext entry
await update_memory_bank(operation="active_context_append", date_str="2026-02-24", title="Step 1", summary="Rubric added.")
```

**See also:** `plan(operation="register", ...)`, `plan`, `manage_file` (fallback for multi-entry updates).

---

### create_plan

Create, list, or get plan files (single tool for plan CRUD).

**USE WHEN:** Creating a plan (`operation="create"`), listing plans (`operation="list"`), or reading a plan by slug (`operation="get"`). Prefer this over writing the plan file with the Write tool so path resolution and filename sanitization are handled consistently.

**RETURNS:** JSON — `CreatePlanResult` (create), `ListPlansResult` (list), or `GetPlanResult` (get).

**Parameters:**

- `operation` (str) - `create` (default), `list`, or `get`.
- `title` (str | None) - Plan title (required when `operation="create"`).
- `content` (str | None) - Full markdown content (required when `operation="create"`).
- `slug` (str | None) - Filename without `.md` (optional for create; required when `operation="get"`).
- `include_archive` (bool) - Include archive plans when `operation="list"` (default: false).
- `response_format` (str) - `content` or `metadata` when `operation="get"` (default: `content`).
- `source` (str) - `"local"` (default) or `"canonical"` for `list`/`get` only:
  reads the git-verified canonical main worktree from a linked worktree and
  attaches a `provenance` block. See
  [Canonical cross-worktree reads](#canonical-cross-worktree-reads).

**Description:**

- **create:** Resolves plans directory via project structure; sanitizes slug/filename; writes content to `{plans_dir}/{slug}.md`; creates plans directory if needed.
- **list:** Returns list of plan entries (slug, optional title) under plans directory; optionally includes archive.
- **get:** Reads plan by slug; returns full content or metadata (title, **Status** value).

**Returns:**

**Success:**

```json
{
  "status": "success",
  "file_path": "/path/to/.cortex/plans/phase-x-feature.md",
  "message": "Plan created at ...",
  "error": null
}
```

**Error:**

```json
{
  "status": "error",
  "file_path": null,
  "message": "Failed to create plan file",
  "error": "Could not generate valid filename from title or slug"
}
```

**Examples:**

```python
# Create plan
await create_plan(
    operation="create",
    title="Phase 60: Structured plan tools",
    content="# Phase 60\n\n**Status**: Pending\n\n## Goal\n...",
    slug="phase-60-structured-plan-tools",
)
# List plans
await create_plan(operation="list", include_archive=False)
# Get plan content or metadata
await create_plan(operation="get", slug="phase-60-feature", response_format="content")
await create_plan(operation="get", slug="phase-60-feature", response_format="metadata")
# Read current approved plans/results from canonical main in a worktree
await create_plan(operation="list", source="canonical", include_archive=True)
await create_plan(operation="get", slug="approved-result", source="canonical")
```

### Plan acceptance criteria

New plans carry `acceptance: 1` in either creation mode and when Cortex generates
a plan itself. Put checks under `## Success Criteria`, or under `## Verification`
in staged plans. One row is enough when the plan has one mandatory check.

```markdown
- [required] coverage | Meet the coverage requirement | Read the coverage report | >= 95%
- [recommended] stretch-coverage | Increase coverage further | Read the coverage report | >= 99%
```

A row has a unique lowercase ID, requirement, method, and expected result.
For numeric checks, use `>=`, `<=`, `==`, `>`, or `<` with a decimal and an
optional percent sign. A result uses the same unit. Cortex checks the record
structure and compares structured values. Reviewers assess whether the cited
evidence establishes nonnumeric expectations. Required criteria apply alongside
the project gate. Recommended results are advisory.

Plans with incomplete definitions can remain PENDING. Publication seals complete
definitions. Registration can seal subsequently completed draft definitions.
`plan(operation="graph")` explains readiness refusals in `acceptance_refusals`.
A valid plan with a failed result remains eligible for the existing owner to fix
and retry.

Use `plan(operation="get", slug="example")` to read `content_sha256`, then
`plan(operation="enrich", slug="example", content=...)` with this JSON structure.

```json
{
  "expected_sha256": "<content_sha256 from plan get>",
  "results": [
    {
      "criterion_id": "coverage",
      "outcome": "pass",
      "actual": "95%",
      "evidence": "[coverage report](coverage-report.md)"
    }
  ]
}
```

Use `outcome: fail` to record a failing check. `plan(operation="complete")`
requires the exact `plan_file_name` and a passing result and evidence link for
each required criterion. Bulk completion archives and archived-status repairs
apply the same checks. Existing plans without acceptance metadata keep their
original lifecycle.

To revise definitions, use the same `enrich` operation with `expected_sha256`,
`criteria` containing new definition rows, and a nonempty `reason`. Set
`replace_draft: true` to replace unsealed draft rows. A sealed plan permits
additions and keeps earlier definitions binding. The existing Change History
records the definitions touched by the revision and the reason.

### Recover a missing acceptance baseline

Use `plan(operation="repair_acceptance_baseline", slug="example", content=...)`
only when the original version 1 plan was committed without a seal. Supply
`expected_sha256` from `get`, the full `original_commit` ID, a nonempty `reason`
and a boolean `dry_run`. Preview with `true`. After reviewing the original
criteria, repeat with `false` and the same expected digest.

The unique active PENDING plan must have simple frontmatter, valid definitions,
no recorded results and no existing baseline, including a pending seal. Its
entire content must match the only revision for this path, HEAD and the index
in a non-shallow repository. The operation adds only the missing seal. Read
the new digest before submitting evidence through `enrich`. Regular approval
and completion requirements still apply.

### Canonical cross-worktree reads

A legitimate linked git worktree resolves its own project root, so
`plan()` list/get and `manage_file()` read see only the worktree's
`.cortex/` tree — which can be missing or stale while canonical main holds
the current approved plans and validated conclusions. Passing
`source="canonical"` to these **read operations only** reads the
git-verified canonical main worktree instead:

```python
plan(operation="list", source="canonical", include_archive=True)
plan(operation="get", slug="approved-result", source="canonical")
manage_file(operation="read", file_name="activeContext.md", source="canonical")
manage_file(operation="read", file_name=".cortex/reviews/report.md", source="canonical")
```

Rules and semantics:

- **Provenance**: every canonical result carries a `provenance` block.
  For single-file reads (`get`, `manage_file` read) `content_sha256` is
  the sha256 of the exact working-tree bytes captured once for both
  parsing and provenance (these may include uncommitted approved
  content); `plan(operation="list")` provides source and freshness
  metadata without per-file digests. `git_revision` is canonical-root
  HEAD repository context, not a claim the bytes are committed at that
  revision. Local freshness is reported as `local_state` (`missing`,
  `identical`, `diverged`, `ambiguous`, `unsafe`, `unreadable`) for
  single reads, and as `local_missing`/`local_stale`/`local_ambiguous`/
  `local_unreadable`/`local_unsafe` slug lists for list. An unsafe or
  unreadable **local** counterpart still returns the canonical content
  successfully — only the local freshness is marked; no content is
  returned only when the canonical mapping/path is invalid or the read
  itself mutated.
- **Isolation**: defaults remain local; every write/lifecycle operation
  rejects `source="canonical"` before any handler runs; canonical reads
  never write to or initialize the canonical root (no managers, no wiki
  bootstrap there) and never rebind the local project root.
- **Fail-closed**: non-git roots, unlisted or duplicate local worktrees,
  bare/absent main worktrees, cross-repository mappings, non-Cortex
  canonical roots, symlink indirection on `.cortex`/allowed directories
  (canonical side blocks the read; local side marks freshness `unsafe`),
  traversal-style names, and any mutation of the selected bytes or
  canonical HEAD during a read return a typed error and no content
  (`revision_changed_during_read` requires a re-read).
- **Artifact scope**: `manage_file(operation="read", source="canonical")`
  accepts memory-bank filenames plus the closed artifact paths
  `.cortex/reviews/<name>.md`, `.cortex/analyses/<name>.md`, and
  `.cortex/queries/<name>.md`, so result references inside approved
  summaries are readable — never arbitrary paths.

**See also:** `plan(operation="register", ...)`, `update_memory_bank`, `get_structure_info`.

---

### plan(operation="register") (roadmap registration)

Register a plan entry in the roadmap. Use **`plan(operation="register", plan_title=..., description=..., plan_relative_path=..., section=...)`** (consolidated from `register_plan_in_roadmap`).

**USE WHEN:** Registering a newly created plan or updating an existing registration in roadmap.md. Registration identity is the canonical plan path on a registration-shaped row, not an incidental narrative reference. Matching spans live sections, including custom headings; an existing row stays at its original location. The requested section places a row only when no registration exists. Fenced examples and established archive/reference sections are not live registrations. ASCII, en-dash, and em-dash status separators are recognized; multiple live registrations for one path fail without mutation.

Missing rows derive section bounds and first/last insertion targets from live, unfenced lines. Neither headings nor bullets in fenced examples beneath the selected heading can redirect placement; example bytes remain unchanged.

An identical retry succeeds without rewriting either artifact. Roadmap merges compare their original byte preimage under the shared filesystem lock; stale merges fail rather than replacing competing content. Status writes are staged atomically. A status-write failure returns an error and attempts a guarded rollback of the owned roadmap change; rollback conflicts are reported, never overwritten. This is bounded error recovery, not a crash-atomic multi-file transaction. The unfinished-plan removal guard remains in force.

**RETURNS:** JSON with `status`, `file_name`, `message`, `line_inserted` (the inserted or updated entry's one-based line), `section` (the requested insertion destination, not necessarily the existing row's section), and `error` (if any).

**Parameters:**

- `plan_title` (str) - **Required.** Title of the plan (used in roadmap entry).
- `description` (str) - **Required.** One-line or short description for the roadmap entry.
- `plan_relative_path` (str | None) - Optional canonical path to the plan file (recommended): `.cortex/plans/<file>.md`. An explicit path takes precedence over incidental description references. The final explicit `Plan:` label identifies the registration consistently for registration, removal, archive cleanup, and session discovery.
- `status` (str) - Requested status (default: `PENDING`). Default retries preserve established lifecycle/custom status; established `IN_PROGRESS` and `READY` retain their previous precedence even with unmet dependencies. Dependency/clarification blocking prevents an otherwise pending plan from being rendered as pending. Supported explicit transitions from pending update row and frontmatter coherently. Completed plans and canonical completion aliases, including dated aliases, are rejected; completed work belongs in activeContext.md.
- `section` (str) - Insertion destination: `blockers`, `active_work`, `future`, or `pending` (default: `pending`). It does not move an existing canonical registration from another live section.

**Example:**

```python
await plan(
    operation="register",
    plan_title="Phase 60: Structured plan tools",
    description="Reference for structured-plan tools.",
    plan_relative_path=".cortex/plans/phase-60-structured-plan-tools.md",
    status="PENDING",
    section="pending"
)
```

**See also:** `plan`, `update_memory_bank`, `manage_file` (fallback).

---

### plan(operation="complete")

Complete a roadmap plan as one recoverable operation. Cortex validates the
date, progress text, plan filename, roadmap identity, required memory-bank
files, plan content, and archive destination before changing product files.
When `plan_file_name` is supplied, it persists exactly one `status: DONE` and
archives that plan file. With or without a plan file, it removes the roadmap
entry and appends active-context and optional progress entries under one
cross-process lock.

Writes use atomic replacement with expected-content conflict checks. A failed
operation restores only content written by that operation; concurrent edits
produce an explicit recoverable error and retained operation record. An
identical retry after success is a no-op and does not duplicate entries, while
changed retry parameters or an existing archive destination are rejected. The
public `archive_path` remains absolute; persisted operation records store only
validated project-relative paths. Terminal recovery records are bounded, and
records requiring manual recovery are retained.

---

### Link maintenance during plan moves

`complete` with a plan file, `archive_completed`, `archive_cancelled`,
`archive_plan`, and `restore_plan` update links as part of each move.
Cortex resolves outgoing links from the old plan directory and writes paths
relative to the new directory. It also retargets incoming Markdown links in
other active and archived plans, the memory bank, editable wiki pages, and
authored project documentation. A bulk run processes one plan at a time so
mutual links follow both moves, even across different archive categories.

The rewrite uses resolved project paths. It preserves link labels, titles,
queries, fragments, external URLs, and code examples. It leaves unrelated
broken references alone. Generated files, dependency trees, runtime history,
and immutable wiki source snapshots stay outside the editable inventory.
A verified acceptance baseline follows changes to path spelling in a sealed
definition. This operation cannot repair an invalid or missing baseline.

Cancellation and reversible previews list additional referring documents in
`reference_updates`. Apply discovers references again under the completion
lock. Each changed document participates in conflict checks and rollback.
No separate document patch is needed for these link updates.

---

### plan(operation="repair_archive_links")

Use this operation for links broken by earlier moves. Omit `content` for a
read-only preview. To restrict the destination to one archived plan, pass
its exact `slug` without the extension. The default covers all archived plans.

```python
await plan(operation="repair_archive_links")
await plan(operation="repair_archive_links", content='{"dry_run":false}')
```

Apply scans again under the plan completion lock and repairs all unambiguous
matches. For an exact preview, also pass the returned `preview_digest` as
`expected_preview_digest` in the apply JSON. If the proposed changes differ,
Cortex stops before writing. Each replacement checks the document's bytes.
A failed write or target verification triggers rollback of the earlier edits
and reports any conflicting external changes. Repeating a successful repair
leaves the corrected links alone.

The scanner checks missing Markdown destinations in the editable inventory
described above, including sibling links inside archived plans. It requires
a plan path and one matching archived identity. It skips working links,
external URLs, code examples, and unrelated files with the same name.
It preserves link labels, fragments, queries, and plan lifecycle state.
The report includes file and link counts and the first 100 entries each in
`repairs` and `unresolved`, with document paths and line numbers.
Ambiguous identities and missing targets remain unchanged.

---

### plan(operation="archive_cancelled")

Archive one operator-cancelled or retired root-level plan. Pass its exact
`slug` without `.md` and supply this JSON as the `content` string.

```json
{
  "expected_sha256": "<64 lowercase hexadecimal characters from the raw plan bytes>",
  "reason": "Operator cancelled the plan",
  "dry_run": true
}
```

All three fields are required. Preview reports the destination and any live
roadmap registration to remove without writing plan, roadmap, or operation
files. To apply, send the same slug, digest, and reason with `dry_run: false`.
The plan moves to `.cortex/plans/archive/Cancelled/<slug>.md` with
`status: CANCELLED`. The operation rebases the moved plan's project-local
Markdown links, removes its live roadmap registration, and retargets
preserved roadmap references, including historical decisions. It keeps
declared dependencies and leaves them unsatisfied by the cancelled plan.

The response includes the resolved project root, archive path, cancellation
status, and any removed roadmap line. Apply uses the shared recoverable archive
transaction and keeps the reason in its bounded receipt. An identical apply
retry can recover an interrupted operation or confirm a retained successful
receipt. A stale digest, conflicting retry, duplicate identity, completed
plan, or occupied archive destination is rejected. Use
`plan(operation="get", slug=..., response_format="metadata")` or
`plan(operation="list", include_archive=True)` to find the archived record.

---

### plan(operation="archive_plan") and plan(operation="restore_plan")

Use a reversible archive when an authorized operator needs to remove an active
plan from the queue. Use `Deferred` for postponed work and `Reference` for plans
retained for consultation. Both categories retain the plan and its history.
Archived plans remain visible through `plan(operation="get")` and
`plan(operation="list", include_archive=true)`. They stay out of the active
count and Do queue, and their dependents still have an outstanding prerequisite.

1. Preview the chosen operation with the exact bare `slug` and `content` JSON
   containing `category` (`"Deferred"` or `"Reference"`), `reason`, and
   `dry_run: true`. Review
   the source, destination, and projected status returned in the preview.
2. A host administrator adds the exact returned `approval` object to the JSON
   array in `/etc/cortex-plan-archive-approvals.json`. The policy must be a
   regular root-owned file beneath administrator-owned directories with no
   group, world, or Cortex server write access.
3. Apply the same operation with the same slug, category, and reason. Set
   `dry_run: false` and copy `approval_id`, `expected_sha256`,
   `expected_roadmap_sha256`, and `expected_history_sha256` from the approved
   record. Use JSON `null` for a missing history file. Restore requires its
   own preview and approval. Remove approvals from the host file when they
   are no longer needed for the operation or its recovery.

A verified repeat of a completed operation is safe. If Cortex reports that
recovery needs the original operation, retry with that same approval. A
changed plan, roadmap, or lifecycle history requires a fresh preview and
approval. Restore computes the current status from prerequisites and verified
operator holds while retaining the original execution owner.

### plan(operation="graph")

Return the dependency graph for uniquely identified real plan documents. Archived
plans remain vertices so a unique completed archive entry can satisfy
an active plan. Only active plans with recognized `PENDING` or `READY` status are
actionable; explicit `BLOCKED` plans remain blocked, and archived, in-progress,
declined, custom-status, draft, and scaffolding documents are excluded from the
ready queue.

`cancelled` lists plans whose status is `CANCELLED` or a recognized alias
(`CANCELED`, `RETIRED`). Their dependency edges remain visible and dependents
continue to report them as blockers. Deferred and Reference archive entries
also leave dependencies outstanding.

Duplicate slugs are not selected by traversal order. They appear in the
`ambiguous` mapping with plans-root-relative candidate paths and cannot satisfy
dependencies until the identity conflict is resolved. The session brief and
`cortex://context` graph summary report the same ambiguity count; detailed context
also includes `plan_graph_ambiguous`.

---

### plan(operation="set_execution")

Correct the execution owner of one existing active plan using an exact root-level
`slug` (without `.md`) and `content` containing JSON:

```json
{"expected_sha256":"<64 lowercase hex SHA-256 of raw file bytes>","execution":"agent","reason":"Explicitly authorized owner correction","dry_run":true}
```

All four fields are required; `execution` is `agent` or `operator`, `reason` must
be nonempty, and `dry_run` must be a real boolean. A preview returns the proposed
hash without changing bytes; apply uses the same expected preimage with
`dry_run:false`. Both paths recheck identity and bytes under the per-document
lock. Stale hashes, missing or duplicate/conflicting owners, terminal statuses or
titles, archives, ambiguous identities, drafts, README/TEMPLATE scaffolding,
traversal, and symlinks are rejected. Only the unique scalar owner token changes;
quoting, comments, status, identity, body, mode, and all unrelated bytes survive.

The response includes `project_root`, project-relative `target`, `before_sha256`,
`after_sha256`, `previous_execution`, `new_execution`, `reason`, `dry_run`, and
`mutation_performed`. An already-matching owner is a successful no-op. This is an
explicitly authorized metadata correction, not completion or implicit authority
to perform plan actions. It does not register a plan, modify the roadmap, or
broaden `manage_file(operation="patch_document")` frontmatter permissions.

The same finite refusal/evidence contract as `patch_document` applies:
`STALE_BASE` identifies the observed stale preimage and `POLICY_BLOCKED` an
existing identity, path, status, title, owner, or correction-intent guard.
Success/no-op responses retain their existing fields and have no refusal code.

Use the checkout-only SDK bridge without installing or reloading a server:

```bash
/Users/igrechuhin/Repo/Cortex/.venv/bin/python \
  /Users/igrechuhin/Repo/Cortex/scripts/set_plan_execution.py \
  --root /Users/igrechuhin/Repo/TradeWing \
  --slug "$SLUG" --expected-sha256 "$RAW_SHA256" \
  --execution agent --reason "$AUTHORIZED_REASON"
```

This starts a fresh stdio process from the updated local source, identifies the
SDK client as `cortex-local-execution-correction`, and advertises only the
specified project root. The default is dry-run; add `--apply` for the explicitly
authorized correction using the same raw-byte preimage. The local checkout
`.venv` must already contain Cortex and the MCP SDK dependencies. No production
package, client configuration, or running server is modified. Normal backend
initialization still applies; this bridge is not a read-only server sandbox.

The bridge validates the advertised root even for typed refusals, prints the
backend diagnostics, and reports the exact domain code without automatic retry.
Malformed, unknown-code, contradictory, transport-error, or otherwise uncertain
results fail closed and require explicit read-back before any retry, including
errors after a successful replacement. Exercise source-only preview/apply/stale
smoke checks against a disposable root containing an isolated active plan, never
against a live project.

---

### Persistent plan holds and Do selection

`plan(operation="mark_blocked")` returns `POLICY_BLOCKED`. A durable manual
hold comes from `/etc/cortex-plan-holds.json`, a JSON object mapping exact,
canonical absolute paths to active plan files to nonempty reasons. For example:

```json
{
  "/path/to/repo/.cortex/plans/fiber.md": "Await operator review of the rollout"
}
```

A host administrator installs or edits this file outside the agent session.
Use a regular, root-owned file readable by the unprivileged Cortex server,
typically mode `0644`. Its directory and ancestors must be root-owned and
protected from writes by that server. Remove an entry to release its hold and
remove retired entries before reusing a plan path.

`plan(operation="graph")` reports verified reasons in `operator_holds` and
includes the ordered `do_candidates` list. A stale `BLOCKED` row or
frontmatter status has no effect on eligibility. After adding or removing a
hold, use `plan(operation="register", status="PENDING", ...)` with the existing
plan's title, description, section, and path to reconcile both files. The
server resolves the effective status from the hold and dependencies. Completion
also reconciles the plans that declare the completed dependency.

For a temporary prerequisite, Do passes `content` as a JSON map from a
skipped slug to its reason, for example `{"fiber":"Await source data"}`.
This changes only `do_candidates` for the read. A fresh invocation starts with
an empty map.

### plan(operation="repair_status")

Repair one archived legacy plan status after the caller has established exact
completion evidence and created a snapshot. Supply an exact `slug`,
`include_archive=true`, and `status="DONE"`. The operation resolves exactly one
real archived document under the canonical archive root, rejects ambiguous,
active, draft, scaffold, symlinked, missing, malformed, and conflicting-status
targets, and uses the same completion lock with an expected-content atomic write.

Only recognized `PENDING`, `READY`, and already-`DONE` source statuses are
eligible. `BLOCKED`, `IN_PROGRESS`, cancellation aliases, declined, and custom
statuses are preserved. Records in `archive/Cancelled/` are ineligible.
The operation never infers completion from archive location. It returns the
project-relative resolved path, previous and current status, and `changed`; an
already-`DONE` retry is an idempotent success.

---

### list_plans (use plan(operation="list"))

List real plan files: use `plan(operation="list", include_archive=False)`
(zero-arg defaults to listing). Each entry contains `slug`, the frontmatter
`title` with a legacy first-heading fallback, project-relative `relative_path`,
and `archived`. Scaffolding and unfinished step-plan drafts are excluded. The
`list_plans` Python helper is not a separate MCP tool.

---

### get_plan (use plan(operation="get"))

Read a uniquely identified plan by slug: use
`plan(operation="get", slug="phase-60-feature", response_format="content"|"metadata")`.
The result includes its project-relative `relative_path` and either full `content`
or frontmatter-first `title`/`plan_status`. Duplicate active/archive slugs return
an explicit ambiguity error instead of silently choosing one. The `get_plan`
Python helper is not a separate MCP tool.

---

## Phase 50: Consolidated query tools

Single-entry-point tools for Memory Bank and usage analytics (replacing multiple per-operation tools). Use when you need stats, version history, graphs, link parsing/validation, or usage data.

### query_memory_bank

Query Memory Bank with a single tool. Replaces standalone `get_memory_bank_stats`, `get_version_history`, `get_dependency_graph`, `get_link_graph`, `parse_file_links`, `validate_links`, and `resolve_transclusions`.

**USE WHEN:** You need memory bank stats, version history, dependency/link graphs, link parsing or validation, or transclusion resolution. Prefer this over calling multiple separate tools.

**Parameters:**

- `query_type` (str) - **Required.** One of: `stats`, `version_history`, `dependency_graph`, `link_graph`, `parse_links`, `validate_links`, `resolve_transclusions`.
- `file_name` (str | None) - Required for `version_history`, `parse_links`, `validate_links`, `resolve_transclusions`; optional for others.
- `limit` (int) - Max items for version_history (default: 10).
- `format` (str) - Output format for graph types: `"json"` or `"mermaid"` (default: `"json"`).
- `include_transclusions` (bool) - Include transclusions in link_graph (default: True).
- `max_depth` (int) - Max transclusion depth for resolve_transclusions (default: 5).
- `include_token_budget` (bool) - Include token budget in stats (default: True).
- `include_refactoring_history` (bool) - Include refactoring history in stats (default: False).
- `refactoring_days` (int) - Days for refactoring history (default: 90).
- `response_format` (str) - `"concise"` (default) or `"detailed"`. Concise reduces token count.

**Returns:** JSON string. Structure varies by `query_type`. Use `response_format="detailed"` when you need full payloads.

**Example:**

```python
await query_memory_bank(query_type="stats", response_format="concise")
await query_memory_bank(query_type="version_history", file_name="projectBrief.md", limit=5)
await query_memory_bank(query_type="validate_links", file_name="activeContext.md")
```

---

### query_usage

Query usage analytics with a single tool. Replaces standalone `get_tool_usage_stats`, `get_unused_tools`, `get_tool_usage_report`, `get_optimization_recommendations`, `search_usage`, `get_usage_events`, `get_usage_observation`, and `get_usage_timeline`.

**USE WHEN:** You need tool usage stats, unused tools, reports, recommendations, or event/observation/timeline search. Prefer this over calling multiple usage tools.

**Parameters:**

- `query_type` (str) - **Required.** One of: `stats`, `unused`, `report`, `recommendations`, `search`, `events`, `observation`, `timeline`, `anomalies`, `tool_description_optimization`.
- `start_date`, `end_date` (str | None) - Date range for stats/events.
- `tool_name` (str | None) - Filter by tool. **Required** for `tool_description_optimization` (target tool to analyze).
- `response_format` (str) - `"concise"` (default) or `"detailed"`.
- `days` (int) - Days for unused/report (default: 90).
- `min_usage_count`, `min_usage_threshold` (int) - Thresholds for unused.
- `ids`, `observation_id`, `around_id` - For events/observation/timeline.
- `success` (bool | None) - Filter by success.
- `limit` (int) - Max results (default: 50).
- `query` (str | None) - Search query for search type.
- `format` (str) - Output format for report (default: `"markdown"`).
- `include_recommendations` (bool) - Include recommendations (default: True).
- `hours` (int | None) - For `anomalies`: session window in hours (default: 24).

**Returns:** JSON string. Structure varies by `query_type`. Use `response_format="detailed"` for full payloads. For `tool_description_optimization`, returns error_rate, suggestions, ab_test_plan, and meets_optimization_threshold.

**Example:**

```python
await query_usage(query_type="stats", response_format="concise")
await query_usage(query_type="search", query="load_context", limit=20)
await query_usage(query_type="tool_description_optimization", tool_name="load_context", days=30)
```

**Resources (cortex://usage/*):** All query types have corresponding resources. Use these when your client supports MCP resource fetching:

- `cortex://usage/stats`, `cortex://usage/unused`, `cortex://usage/report`, `cortex://usage/optimization-recommendations`, `cortex://usage/observation/{id}`
- `cortex://usage/anomalies/{hours}`, `cortex://usage/tool-optimization/{tool_name}`
- `cortex://usage/events`, `cortex://usage/search/{query}`, `cortex://usage/timeline/{around_id}`
- `cortex://usage/production-monitoring`, `cortex://usage/token-efficiency`, `cortex://usage/redundancy`
- `cortex://usage/session-continuity`, `cortex://usage/tool-frequency`, `cortex://usage/tool-classification`

---

### rollback_file_version (consolidated)

**Use instead:** `manage_file(operation="rollback", file_name="...", version=<int>)`

See [manage_file](#manage_file) for the rollback operation.

---

### check_migration_status

Check if Memory Bank needs migration from old format.

**Parameters:**

**Description:**

Detects if the project uses the old (pre-Phase 1) format and provides information about what migration will do.

**Returns:**

```json
{
  "status": "migration_needed",
  "message": "Old format detected. Run migrate_memory_bank() to upgrade.",
  "old_format_details": {
    "has_old_files": true,
    "missing_metadata": true
  }
}
```

**Status Values:**

- `migration_needed` - Old format detected, migration required
- `up_to_date` - Already using Phase 1 format
- `not_initialized` - No Memory Bank exists yet
- `error` - Check failed

---

### migrate_memory_bank

Migrate Memory Bank from old format to Phase 1 format.

**Parameters:**

- `auto_backup` (bool) - If True, creates timestamped backup (default: True)

**Description:**

Creates backup, initializes metadata index, generates version history, and verifies the migration. Safe to run multiple times - idempotent operation.

**Returns:**

```json
{
  "status": "success",
  "message": "Migration completed successfully",
  "backup_created": true,
  "backup_path": "/path/to/memory-bank-backup-20251225",
  "files_migrated": 7,
  "metadata_created": true
}
```

---

## Phase 2: Link Management Tools

Link parsing, validation, transclusion resolution, and link graph are available via **`query_memory_bank`** with `query_type` set to `parse_links`, `validate_links`, `resolve_transclusions`, or `link_graph`. See [Phase 50: query_memory_bank](#query_memory_bank).

---

## Phase 3: Validation and Quality Tools

Tools for schema validation, duplication detection, quality metrics, and token budget management.

### validate_memory_bank

Run comprehensive validation on Memory Bank files.

**Parameters:**

- `file_name` (str | None) - Optional specific file to validate (if None, validates all files)
- `strict` (bool) - Enable strict validation (warnings treated as errors)

**Description:**

Validates files against schemas checking: required sections presence, recommended sections, heading hierarchy, overall quality.

**Returns:**

```json
{
  "status": "success",
  "validation_passed": true,
  "strict_mode": false,
  "summary": {
    "files_validated": 7,
    "errors": 0,
    "warnings": 2,
    "passed": 7,
    "failed": 0
  },
  "results": [
    {
      "file": "projectBrief.md",
      "passed": true,
      "errors": [],
      "warnings": ["Missing recommended section: ## Constraints"],
      "suggestions": ["Consider adding a Constraints section"]
    }
  ]
}
```

---

### check_duplications

Find duplicate or highly similar content across files.

**Parameters:**

- `threshold` (float) - Similarity threshold (0.0-1.0) to flag as duplicate (default: 0.85)
- `suggest_fixes` (bool) - Include refactoring suggestions in output (default: True)

**Description:**

Scans all files for duplicated content and suggests refactoring opportunities using transclusions.

**Returns:**

```json
{
  "status": "success",
  "threshold": 0.85,
  "summary": {
    "files_scanned": 7,
    "exact_duplicates": 2,
    "similar_sections": 5,
    "total_issues": 7,
    "potential_token_savings": 1200
  },
  "exact_duplicates": [
    {
      "content": "## Project Goals\n...",
      "files": ["projectBrief.md", "productContext.md"],
      "token_count": 150,
      "suggestion": "Extract to shared-goals.md and use {{include: shared-goals.md}}"
    }
  ],
  "similar_content": [
    {
      "files": ["file1.md", "file2.md"],
      "similarity": 0.92,
      "sections": ["## Architecture", "## System Design"]
    }
  ]
}
```

---

### get_quality_score

Calculate Memory Bank quality score and health metrics.

**Parameters:**

- `detailed` (bool) - Include detailed breakdown and recommendations (default: True)

**Description:**

Analyzes Memory Bank providing: overall quality score (0-100), category breakdown, letter grade (A/B/C/D/F), health status and recommendations.

**Returns:**

```json
{
  "status": "success",
  "overall_score": 87,
  "grade": "B+",
  "status_health": "healthy",
  "breakdown": {
    "completeness": {"score": 90, "weight": 25, "weighted": 22.5},
    "consistency": {"score": 85, "weight": 25, "weighted": 21.25},
    "freshness": {"score": 80, "weight": 15, "weighted": 12.0},
    "structure": {"score": 90, "weight": 20, "weighted": 18.0},
    "token_efficiency": {"score": 85, "weight": 15, "weighted": 12.75}
  },
  "issues": [
    {
      "category": "consistency",
      "severity": "medium",
      "description": "3 duplicate sections found"
    }
  ],
  "recommendations": [
    "Consider consolidating duplicate content using transclusions",
    "Update stale files that haven't been modified in 90+ days"
  ]
}
```

**Grade Scale:**

- A: 90-100 (Excellent)
- B: 80-89 (Good)
- C: 70-79 (Fair)
- D: 60-69 (Needs Improvement)
- F: 0-59 (Poor)

---

### check_token_budget

Check token usage against budget and get projections.

**Parameters:**

- `include_projections` (bool) - Include growth projections (default: True)

**Description:**

Analyzes current token usage across all files and compares to configured budgets.

**Returns:**

```json
{
  "status": "success",
  "budget_status": "healthy",
  "current_usage": {
    "total_tokens": 8500,
    "average_per_file": 1214
  },
  "budget_limits": {
    "max_total_tokens": 50000,
    "max_per_file": 5000,
    "warning_threshold": 80
  },
  "usage_percentage": 17.0,
  "remaining_tokens": 41500,
  "per_file_breakdown": [
    {
      "file": "projectBrief.md",
      "tokens": 1234,
      "percentage": 14.5,
      "status": "healthy"
    }
  ],
  "projections": {
    "at_current_rate": {
      "days_until_warning": 120,
      "days_until_limit": 180
    }
  }
}
```

**Budget Status:**

- `healthy` - Under warning threshold
- `warning` - Over warning threshold but under limit
- `over_budget` - Exceeds configured limit

---

### configure_validation

View or update validation configuration.

**Parameters:**

- `config_key` (str | None) - Configuration key to set (dot notation: "token_budget.max_total_tokens")
- `config_value` (str | None) - Value to set (will be parsed as JSON)
- `show_current` (bool) - Show current configuration (default: False)

**Description:**

Allows viewing/updating validation settings stored in `.cortex/config/validation.json`.

**Returns:**

View configuration:

```json
{
  "status": "success",
  "action": "view",
  "configuration": {
    "token_budget": {
      "max_total_tokens": 50000,
      "max_per_file": 5000
    },
    "validation": {
      "strict_mode": false,
      "check_links": true
    }
  }
}
```

Update configuration:

```json
{
  "status": "success",
  "action": "updated",
  "key": "token_budget.max_total_tokens",
  "value": 60000,
  "message": "Configuration updated successfully"
}
```

---

## Phase 4: Token Optimization Tools

Tools for smart context loading, relevance scoring, summarization, and custom rules integration.

**Context workflow (two-step pattern for efficiency)**: Use the two-step pattern for optimal token efficiency:

1. **First**: Call `load_context(task_description="...", depth="metadata_only", token_budget=...)` to get a lightweight context map (~500 tokens) with file names, sections, token counts, and relevance scores.
2. **Then**: Use `manage_file(file_name="[file]", operation="read", sections=["## Section Name"])` to drill into specific relevant sections on demand.
This provides 90%+ token savings compared to full file loads. Essential sections (e.g., "## Current Focus" and "## Next Steps" from activeContext.md) are automatically loaded in full via the hybrid retrieval strategy even when `depth="metadata_only"`.

**Alternative workflows**: For full context upfront, use `load_context(depth="full")` or `depth="summary"`. For incremental loading, use `load_context(strategy="progressive", loading_strategy="by_relevance"|"by_priority"|"by_dependencies")`. When usage search or fetch-by-ID tools are available, prefer `query_usage(query_type="search", ...)` then fetch by ID instead of loading full history.

### load_context

Load relevant context for a task within token budget.

This tool should be called at the START of any task to:

- Load memory bank files relevant to the task
- Load applicable rules and patterns
- Provide project context before making changes

**Parameters:**

- `task_description` (str) - Description of the task or work to be done
- `token_budget` (int | None) - Maximum tokens allowed (defaults to config value)
- `strategy` (str) - Loading strategy (default: "dependency_aware")
  - `"priority"` - Greedy selection by predefined priority
  - `"dependency_aware"` - Includes dependency trees
  - `"section_level"` - Partial file inclusion
  - `"hybrid"` - Combines multiple strategies
  - `"progressive"` - Incremental loading (replaces former `load_progressive_context`); use with `loading_strategy` for order (e.g. `by_relevance`, `by_priority`, `by_dependencies`)
- `depth` (str | None) - Content depth level (default: auto-selects based on token_budget)
  - `"metadata_only"` - Returns context map (file names, sections, token counts, relevance) without full content (~500 tokens). Essential sections (e.g., "## Current Focus" from activeContext.md) are automatically loaded in full via hybrid retrieval strategy.
  - `"summary"` - Returns first paragraph of each file + section headings (~5000-15000 tokens)
  - `"full"` - Returns full file contents (default for budgets > 15000)
  - Auto-selection: budget < 5000 → metadata_only, budget 5000-15000 → summary, budget > 15000 → full
- `loading_strategy` (str | None) - Required when strategy="progressive". Options: "by_relevance" (default), "by_priority", "by_dependencies"
- `response_format` (str) - Response format: "concise" (default) or "detailed"

**Explicit budget for non-trivial tasks:** For **non-trivial** tasks (implement, fix, debug, refactor, test, optimize), an **explicit non-zero** `token_budget` is required. **Omitting** `token_budget` or passing `token_budget=0` returns a **validation error**; use e.g. 10,000 for implement/add, 15,000 for fix/debug. For **trivial** tasks, omitting `token_budget` or passing 0 uses the config default. Always pass an explicit budget for implement, fix, debug, and planning flows.

**Description:**

Uses relevance scoring and loading strategies to select the best subset of Memory Bank files that fit within a token budget. Supports hybrid retrieval strategy: when `depth="metadata_only"`, essential sections from configured files (e.g., "## Current Focus" and "## Next Steps" from activeContext.md) are automatically loaded in full, while other files return metadata only. Use the two-step pattern: `load_context(depth="metadata_only")` → `manage_file(sections=[...])` for optimal token efficiency (90%+ savings).

**Returns:**

For `depth="full"` or `depth="summary"`:

```json
{
  "status": "success",
  "task_description": "Implement authentication system",
  "token_budget": 10000,
  "strategy": "dependency_aware",
  "depth": "full",
  "selected_files": ["systemPatterns.md", "techContext.md"],
  "selected_sections": {"techContext.md": ["## Security"]},
  "total_tokens": 8500,
  "utilization": 85.0,
  "excluded_files": ["progress.md"],
  "relevance_scores": {
    "systemPatterns.md": 0.95,
    "techContext.md": 0.88
  }
}
```

For `depth="metadata_only"` (hybrid retrieval):

```json
{
  "status": "success",
  "task_description": "Implement authentication system",
  "token_budget": 10000,
  "strategy": "dependency_aware",
  "depth": "metadata_only",
  "files": [
    {
      "name": "systemPatterns.md",
      "total_tokens": 1500,
      "last_modified": "2026-02-16T10:00:00",
      "relevance_score": 0.95,
      "sections": [
        {"heading": "## Architecture", "tokens": 500, "level": 2},
        {"heading": "## Security Patterns", "tokens": 1000, "level": 2}
      ]
    }
  ],
  "total_files": 7,
  "total_tokens_available": 15000,
  "always_loaded": {
    "activeContext.md": "## Current Focus\n\nWorking on Phase 51.\n\n## Next Steps\n\nComplete Step 5."
  },
  "always_loaded_tokens": 50,
  "total_tokens": 550,
  "utilization": 0.06
}
```

---

### summarize_content

Summarize Memory Bank content to reduce token usage.

**Parameters:**

- `file_name` (str | None) - File to summarize (None for all files)
- `target_reduction` (float) - Target token reduction (0.5 = reduce by 50%, default: 0.5)
- `strategy` (str) - Strategy (default: `"extract_key_sections"`)
  - `"extract_key_sections"` - **Non-rewriting** (but not lossless): drops whole sections and discloses them; every kept section stays byte-identical, in source order
  - `"compress_verbose"` - **Lossy**: rewrites lines and elides code blocks
  - `"headers_only"` - **Lossy**: outline view, keeps partial bodies

**Description:**

Reduces Memory Bank files to fit a token budget. Under the default
`extract_key_sections` strategy nothing is paraphrased: whole sections are
dropped and every kept section is reproduced exactly as authored, including
its original heading level and its position in the document.

The call is **gated on the target**. A summary that misses `target_reduction`
(beyond a 5-point tolerance) is rejected: its `summary` is blanked and
`rejected_reason` explains why, so an inadequate summary cannot be consumed by
accident. `status` is `"error"` when fewer than 60% of attempted files met the
target, or when nothing could be summarized at all.

**Returns:**

```json
{
  "status": "success",
  "strategy": "extract_key_sections",
  "target_reduction": 0.5,
  "files_summarized": 1,
  "files_meeting_target": 1,
  "files_below_target": [],
  "files_skipped": [],
  "total_original_tokens": 813,
  "total_summarized_tokens": 216,
  "total_reduction": 0.73,
  "results": [
    {
      "file_name": "projectBrief.md",
      "original_tokens": 813,
      "summary_tokens": 216,
      "reduction": 0.7343173431734318,
      "summary": "# Project Brief\nGoal: ship the gate. ...",
      "strategy": "extract_key_sections",
      "sections_kept": 2,
      "sections_removed": 1,
      "met_target": true,
      "skipped_reason": null,
      "rejected_reason": null,
      "dropped_sections": [
        {
          "name": "Examples",
          "score": 0.2,
          "tokens": 604,
          "reason": "budget_exceeded"
        }
      ]
    }
  ]
}
```

**Response fields:**

- `files_meeting_target` / `files_below_target` - target-compliance counts and the names that missed
- `files_skipped` - files that could not be read; each also appears in `results` with a `skipped_reason`
- `error` - present only when `status` is `"error"`, naming the shortfall
- `results[].reduction` - floored at 0.0; a strategy that grows content reports 0, with the true token counts alongside
- `results[].dropped_sections` - per-drop provenance: section name, its relevance score, its token cost, and the reason

---

### get_relevance_scores

Get relevance scores for all Memory Bank files.

**Parameters:**

- `task_description` (str) - Description of the task
- `include_sections` (bool) - Whether to include section-level scores (default: False)

**Description:**

Scores files and optionally sections based on their relevance to a given task description using TF-IDF and dependency-based scoring.

**Returns:**

```json
{
  "status": "success",
  "task_description": "Implement authentication",
  "files_scored": 7,
  "file_scores": {
    "systemPatterns.md": 0.95,
    "techContext.md": 0.88,
    "projectBrief.md": 0.72,
    "progress.md": 0.15
  },
  "section_scores": {
    "techContext.md": {
      "## Security": 0.95,
      "## Architecture": 0.70
    }
  }
}
```

---

### configure_optimization

View or update optimization configuration.

**Parameters:**

- `config_key` (str | None) - Configuration key in dot notation (e.g., "token_budget.default_budget")
- `config_value` (str | None) - New value to set (as JSON string)
- `show_current` (bool) - Show current configuration (default: False)
**Description:**

Allows viewing and modifying optimization settings like token budgets, loading strategies, and relevance weights stored in `.cortex/config/optimization.json`.

**Returns:**

View configuration:

```json
{
  "status": "success",
  "action": "view",
  "configuration": {
    "token_budget": {
      "default_budget": 10000,
      "max_budget": 50000
    },
    "loading": {
      "default_strategy": "by_relevance",
      "default_priority": ["projectBrief.md", "..."]
    },
    "summarization": {
      "default_strategy": "extract_key_sections",
      "target_reduction": 0.5
    }
  },
  "config_file": "/path/to/.cortex/config/optimization.json"
}
```

---

### index_rules

Index custom rules from configured rules folder.

**Parameters:**

- `force` (bool) - Force reindexing even if recently indexed (default: False)
**Description:**

Scans the rules folder (e.g., `.cortex/rules`) and indexes all rule files for use in context optimization.

**Returns:**

```json
{
  "status": "success",
  "message": "Indexed 12 rules from .cortex/rules",
  "rules_indexed": 12,
  "total_tokens": 3500,
  "rules_by_category": {
    "python": 5,
    "testing": 3,
    "security": 4
  },
  "last_indexed": "2025-12-25T15:00:00Z"
}
```

---

### get_relevant_rules

Get custom rules relevant to a task description.

**Parameters:**

- `task_description` (str) - Description of the task
- `max_tokens` (int | None) - Maximum tokens for rules (defaults to config)
- `min_relevance_score` (float | None) - Minimum relevance score (defaults to config)
**Description:**

Retrieves indexed rules that are relevant to the given task, useful for providing context-specific guidelines.

**Returns:**

```json
{
  "status": "success",
  "task_description": "Write unit tests for authentication",
  "max_tokens": 2000,
  "min_relevance_score": 0.3,
  "rules_count": 5,
  "total_tokens": 1800,
  "rules": [
    {
      "file": "testing-standards.md",
      "relevance_score": 0.92,
      "tokens": 450,
      "content": "# Testing Standards\n..."
    },
    {
      "file": "python-best-practices.md",
      "relevance_score": 0.75,
      "tokens": 380,
      "content": "# Python Best Practices\n..."
    }
  ]
}
```

---

## Phase 5.1: Pattern Analysis and Insights

Tools for analyzing usage patterns and structure to identify optimization opportunities.

### analyze_usage_patterns

Analyze Memory Bank usage patterns.

**Parameters:**

- `time_range_days` (int) - Number of days to analyze (default: 30)
- `min_access_count` (int) - Minimum access count to include (default: 1)
- `include_co_access` (bool) - Include frequently co-accessed file pairs (default: True)
- `include_unused` (bool) - Include analysis of unused/stale files (default: True)
- `include_task_patterns` (bool) - Include task-based access patterns (default: True)
- `include_temporal` (bool) - Include temporal patterns (default: True)
**Description:**

Tracks file access frequency, identifies frequently co-accessed files, detects unused/stale content, and analyzes task-based and temporal access patterns.

**Returns:**

```json
{
  "status": "success",
  "time_range_days": 30,
  "analysis": {
    "access_frequency": {
      "projectBrief.md": 45,
      "activeContext.md": 38,
      "progress.md": 12
    },
    "co_access_patterns": [
      {
        "files": ["systemPatterns.md", "techContext.md"],
        "co_access_count": 25,
        "confidence": 0.85
      }
    ],
    "unused_files": [
      {
        "file": "old-notes.md",
        "days_since_access": 120,
        "recommendation": "Consider archiving"
      }
    ],
    "task_patterns": {
      "authentication": ["systemPatterns.md", "techContext.md"],
      "testing": ["progress.md", "activeContext.md"]
    },
    "temporal_patterns": {
      "hourly": {"peak_hour": 14, "access_count": 25},
      "daily": {"peak_day": "Monday", "access_count": 150},
      "weekly": {"trend": "increasing"}
    }
  }
}
```

---

### analyze_structure

Analyze Memory Bank structure and organization.

**Parameters:**

- `include_organization` (bool) - Include file organization analysis (default: True)
- `include_anti_patterns` (bool) - Check for organizational anti-patterns (default: True)
- `include_complexity` (bool) - Calculate complexity metrics (default: True)
- `include_dependency_chains` (bool) - Find long dependency chains (default: True)
- `max_chain_length` (int) - Maximum chain length to search for (default: 10)
**Description:**

Analyzes file organization, detects anti-patterns, measures complexity metrics, and identifies problematic dependency chains.

**Returns:**

```json
{
  "status": "success",
  "analysis": {
    "organization": {
      "total_files": 7,
      "average_size_tokens": 1214,
      "file_size_distribution": {
        "small (<500 tokens)": 1,
        "medium (500-2000 tokens)": 5,
        "large (>2000 tokens)": 1
      }
    },
    "anti_patterns": [
      {
        "type": "oversized_file",
        "file": "systemPatterns.md",
        "size_tokens": 3500,
        "recommendation": "Consider splitting into smaller files"
      },
      {
        "type": "orphaned_file",
        "file": "notes.md",
        "recommendation": "No dependencies - consider removing or linking"
      }
    ],
    "complexity": {
      "max_dependency_depth": 3,
      "cyclomatic_complexity": 12,
      "fan_in_fan_out": {
        "projectBrief.md": {"fan_in": 0, "fan_out": 3}
      }
    },
    "dependency_chains": [
      {
        "chain": ["projectBrief.md", "productContext.md", "techContext.md"],
        "length": 3,
        "complexity_score": 0.6
      }
    ]
  }
}
```

---

### get_optimization_insights

Generate AI-driven insights and recommendations.

**Parameters:**

- `min_impact_score` (float) - Minimum impact score (0-1) to include (default: 0.5)
- `categories` (str | None) - Comma-separated list of categories or None for all
  - Categories: `usage`, `organization`, `redundancy`, `dependencies`, `quality`
- `include_reasoning` (bool) - Include detailed reasoning for insights (default: True)
- `export_format` (str) - Export format: `json`, `markdown`, or `text` (default: "json")
**Description:**

Combines pattern and structure analysis to generate actionable insights with specific recommendations for improvement.

**Returns:**

JSON format:

```json
{
  "status": "success",
  "insights": [
    {
      "category": "usage",
      "severity": "high",
      "impact_score": 0.85,
      "title": "Frequently co-accessed files should be consolidated",
      "description": "systemPatterns.md and techContext.md are accessed together 85% of the time",
      "recommendation": "Consider using transclusions to reduce duplication",
      "estimated_token_savings": 500,
      "reasoning": "High co-access pattern indicates related content"
    }
  ],
  "summary": {
    "total_insights": 8,
    "high_impact": 3,
    "medium_impact": 4,
    "low_impact": 1,
    "estimated_total_savings": 1200
  }
}
```

Markdown format:

```markdown
# Memory Bank Optimization Insights

## High Impact (3)

### Frequently co-accessed files should be consolidated

**Category:** Usage | **Impact Score:** 0.85

systemPatterns.md and techContext.md are accessed together 85% of the time.

**Recommendation:** Consider using transclusions to reduce duplication

**Estimated Token Savings:** 500 tokens
...
```

---

## Phase 5.2: Refactoring Suggestions

Tools for generating intelligent refactoring suggestions based on pattern analysis.

### suggest_consolidation

Suggest content consolidation opportunities.

**Parameters:**

- `min_similarity` (float) - Minimum similarity score for consolidation (0-1, default: 0.80)
- `target_reduction` (float) - Target token reduction ratio (0-1, default: 0.30)
- `suggest_transclusion` (bool) - Include transclusion syntax suggestions (default: True)
- `files` (str | None) - Comma-separated list of files to analyze, or None for all
**Description:**

Detects duplicate and similar content across files and suggests consolidation strategies using transclusion and shared sections.

**Returns:**

```json
{
  "status": "success",
  "total_opportunities": 5,
  "total_token_savings": 1200,
  "opportunities": [
    {
      "id": "consol-001",
      "type": "exact_duplicate",
      "files": ["projectBrief.md", "productContext.md"],
      "content_preview": "## Project Goals\nOur primary objectives are...",
      "similarity_score": 1.0,
      "tokens": 250,
      "suggestion": {
        "action": "extract",
        "target_file": "shared/project-goals.md",
        "transclusion": "{{include: shared/project-goals.md}}"
      },
      "estimated_savings": 250
    },
    {
      "id": "consol-002",
      "type": "similar_content",
      "files": ["systemPatterns.md", "techContext.md"],
      "sections": ["## Architecture", "## System Design"],
      "similarity_score": 0.87,
      "tokens": 450,
      "suggestion": {
        "action": "consolidate",
        "approach": "Merge into single section with transclusions"
      },
      "estimated_savings": 180
    }
  ],
  "summary": {
    "top_opportunity": {
      "id": "consol-001",
      "savings": 250
    },
    "average_savings": 240
  }
}
```

---

### suggest_file_splits

Suggest files that should be split.

**Parameters:**

- `max_file_size` (int) - Maximum recommended file size in tokens (default: 5000)
- `max_sections` (int) - Maximum recommended number of sections per file (default: 10)
- `files` (str | None) - Comma-separated list of files to analyze, or None for all
**Description:**

Identifies large or complex files and recommends splitting strategies to improve context loading efficiency and maintainability.

**Returns:**

```json
{
  "status": "success",
  "total_recommendations": 2,
  "recommendations": [
    {
      "id": "split-001",
      "file": "systemPatterns.md",
      "current_tokens": 6500,
      "current_sections": 15,
      "reason": "File exceeds recommended size and section count",
      "strategy": "by_topics",
      "split_points": [
        {
          "line": 45,
          "section": "## Authentication Patterns",
          "new_file": "patterns/authentication.md",
          "tokens": 1500
        },
        {
          "line": 120,
          "section": "## Data Access Patterns",
          "new_file": "patterns/data-access.md",
          "tokens": 1800
        }
      ],
      "estimated_impact": {
        "original_load_time": "high",
        "new_load_time": "medium",
        "maintainability_improvement": "significant",
        "context_efficiency": "+35%"
      }
    }
  ],
  "summary": {
    "files_to_split": 2,
    "total_new_files": 5,
    "average_reduction": "55%"
  }
}
```

---

### suggest_reorganization

Suggest structural reorganization.

**Parameters:**

- `optimize_for` (str) - Optimization goal (default: "dependency_depth")
  - `"dependency_depth"` - Minimize dependency chain length
  - `"category_based"` - Organize by inferred categories
  - `"complexity"` - Reduce overall complexity
- `suggest_new_structure` (bool) - Include detailed new structure proposal (default: True)
- `preserve_history` (bool) - Preserve version history when reorganizing (default: True)
**Description:**

Analyzes current structure and proposes improvements to reduce complexity, optimize dependencies, and improve file organization.

**Returns:**

```json
{
  "status": "success",
  "plan": {
    "id": "reorg-001",
    "optimization_goal": "dependency_depth",
    "current_state": {
      "max_depth": 5,
      "avg_depth": 2.8,
      "complexity_score": 0.72
    },
    "proposed_state": {
      "max_depth": 3,
      "avg_depth": 1.9,
      "complexity_score": 0.45
    },
    "actions": [
      {
        "type": "move",
        "file": "techContext.md",
        "from": "memory-bank/",
        "to": "memory-bank/technical/",
        "reason": "Groups with similar technical files"
      },
      {
        "type": "rename",
        "file": "progress.md",
        "new_name": "status/current-progress.md",
        "reason": "Better categorization"
      },
      {
        "type": "create_category",
        "name": "technical",
        "files": ["techContext.md", "systemPatterns.md"],
        "reason": "Group related technical documentation"
      }
    ],
    "estimated_impact": {
      "files_moved": 3,
      "categories_created": 2,
      "complexity_reduction": "38%",
      "dependency_improvement": "45%"
    },
    "risks": [
      "May break external references to moved files"
    ],
    "benefits": [
      "Clearer organization",
      "Reduced dependency depth",
      "Improved context loading efficiency"
    ]
  },
  "preview": {
    "before": "memory-bank/\n  projectBrief.md\n  techContext.md\n  ...",
    "after": "memory-bank/\n  core/\n    projectBrief.md\n  technical/\n    techContext.md\n  ..."
  }
}
```

---

### preview_refactoring

Preview the impact of a refactoring suggestion.

**Parameters:**

- `suggestion_id` (str) - ID of the refactoring suggestion to preview
- `show_diff` (bool) - Include diff preview of changes (default: True)
- `estimate_impact` (bool) - Include estimated impact analysis (default: True)
**Description:**

Shows detailed information about what changes would be made, which files would be affected, and what the estimated impact would be.

**Returns:**

```json
{
  "status": "success",
  "suggestion_id": "consol-001",
  "preview": {
    "type": "consolidation",
    "files_affected": ["projectBrief.md", "productContext.md"],
    "files_created": ["shared/project-goals.md"],
    "changes": [
      {
        "file": "projectBrief.md",
        "action": "replace_section",
        "section": "## Project Goals",
        "with": "{{include: shared/project-goals.md}}",
        "diff": "- ## Project Goals\n- Our primary objectives...\n+ {{include: shared/project-goals.md}}"
      }
    ]
  },
  "estimated_impact": {
    "token_savings": 250,
    "files_modified": 2,
    "files_created": 1,
    "complexity_change": "-15%",
    "maintainability_improvement": "+20%"
  },
  "risks_and_benefits": {
    "risks": [
      "Adds transclusion dependency",
      "Slightly increases loading complexity"
    ],
    "benefits": [
      "Eliminates duplicate content",
      "Single source of truth for project goals",
      "Easier to maintain consistency"
    ]
  }
}
```

---

## Phase 5.3-5.4: Safe Execution and Learning

Tools for safe refactoring execution with rollback support and learning from user feedback.

### approve_refactoring

Approve a refactoring suggestion.

**Parameters:**

- `suggestion_id` (str) - ID of the suggestion to approve
- `auto_apply` (bool) - If True, automatically apply after approval (default: False)
- `user_comment` (str | None) - Optional comment explaining the approval
**Description:**

Marks a suggestion as approved and optionally applies it immediately. Approved suggestions can be executed using `apply_refactoring`.

**Returns:**

```json
{
  "status": "success",
  "approval_id": "appr-001",
  "suggestion_id": "consol-001",
  "approved_at": "2025-12-25T15:30:00Z",
  "applied": false,
  "message": "Suggestion approved successfully",
  "next_steps": [
    "Use apply_refactoring(suggestion_id='consol-001') to execute"
  ]
}
```

With auto_apply=True:

```json
{
  "status": "success",
  "approval_id": "appr-001",
  "suggestion_id": "consol-001",
  "applied": true,
  "execution_id": "exec-001",
  "message": "Suggestion approved and applied successfully"
}
```

---

### apply_refactoring

Apply an approved refactoring suggestion.

**Parameters:**

- `suggestion_id` (str) - ID of the suggestion to apply
- `approval_id` (str | None) - Optional approval ID (auto-finds if not provided)
- `dry_run` (bool) - If True, simulate without making actual changes (default: False)
- `validate_first` (bool) - If True, validate before executing (default: True)
**Description:**

Executes the refactoring operations defined in a suggestion. Creates a snapshot before making changes and validates the operations.

**Returns:**

```json
{
  "status": "success",
  "execution_id": "exec-001",
  "suggestion_id": "consol-001",
  "executed_at": "2025-12-25T15:35:00Z",
  "files_modified": 2,
  "files_created": 1,
  "snapshot_created": true,
  "snapshot_id": "snap-001",
  "changes_made": [
    {
      "file": "projectBrief.md",
      "action": "modified",
      "changes": "Replaced section with transclusion"
    },
    {
      "file": "shared/project-goals.md",
      "action": "created",
      "content_tokens": 250
    }
  ],
  "validation": {
    "passed": true,
    "warnings": [],
    "errors": []
  },
  "message": "Refactoring applied successfully"
}
```

Dry run:

```json
{
  "status": "success",
  "dry_run": true,
  "would_modify": 2,
  "would_create": 1,
  "preview": "..."
}
```

---

### rollback_refactoring

Rollback a previously applied refactoring.

**Parameters:**

- `execution_id` (str) - ID of the execution to rollback
- `restore_snapshot` (bool) - If True, restore from pre-refactoring snapshot (default: True)
- `preserve_manual_changes` (bool) - If True, try to preserve manual edits (default: True)
- `dry_run` (bool) - If True, simulate without making changes (default: False)
**Description:**

Restores files to their state before the refactoring was applied. Can detect and preserve manual changes made after the refactoring.

**Returns:**

```json
{
  "status": "success",
  "execution_id": "exec-001",
  "rolled_back_at": "2025-12-25T16:00:00Z",
  "snapshot_id": "snap-001",
  "files_restored": 2,
  "files_removed": 1,
  "manual_changes_detected": true,
  "manual_changes_preserved": true,
  "conflicts": [],
  "changes": [
    {
      "file": "projectBrief.md",
      "action": "restored",
      "from_snapshot": true
    },
    {
      "file": "shared/project-goals.md",
      "action": "removed",
      "reason": "Created by refactoring"
    }
  ],
  "message": "Refactoring rolled back successfully"
}
```

---

### get_refactoring_history

Get history of applied refactorings.

**Parameters:**

- `time_range_days` (int) - Number of days to include in history (default: 90)
- `include_rollbacks` (bool) - Include rolled back executions (default: True)
**Description:**

Shows all refactorings that have been executed, including their status, impact, and whether they were rolled back.

**Returns:**

```json
{
  "status": "success",
  "time_range_days": 90,
  "total_executions": 12,
  "active_executions": 10,
  "rolled_back_executions": 2,
  "executions": [
    {
      "execution_id": "exec-001",
      "suggestion_id": "consol-001",
      "type": "consolidation",
      "executed_at": "2025-12-25T15:35:00Z",
      "status": "active",
      "files_modified": 2,
      "token_savings": 250,
      "rolled_back": false
    },
    {
      "execution_id": "exec-002",
      "suggestion_id": "split-001",
      "type": "file_split",
      "executed_at": "2025-12-20T10:00:00Z",
      "status": "rolled_back",
      "rolled_back_at": "2025-12-22T14:00:00Z",
      "rollback_reason": "User preferred original structure"
    }
  ],
  "statistics": {
    "total_token_savings": 1200,
    "average_savings_per_execution": 120,
    "success_rate": 0.83
  }
}
```

---

### provide_feedback

Provide feedback on a refactoring suggestion.

**Parameters:**

- `suggestion_id` (str) - ID of the suggestion to provide feedback on
- `feedback_type` (str) - Type of feedback: `"helpful"`, `"not_helpful"`, or `"incorrect"`
- `comment` (str | None) - Optional comment explaining the feedback
- `adjust_preferences` (bool) - If True, update learning preferences (default: True)
**Description:**

Allows giving feedback that helps the system learn and improve future suggestions. Feedback can be "helpful", "not_helpful", or "incorrect".

**Returns:**

```json
{
  "status": "success",
  "suggestion_id": "consol-001",
  "feedback_recorded": true,
  "feedback_type": "helpful",
  "recorded_at": "2025-12-25T16:30:00Z",
  "preferences_updated": true,
  "learning_summary": {
    "pattern_reinforced": "consolidation_for_duplicates",
    "confidence_adjustment": "+0.05",
    "total_feedback_count": 45,
    "positive_feedback_rate": 0.87
  },
  "message": "Thank you for your feedback! This helps improve future suggestions."
}
```

---

### configure_learning

Configure learning and adaptation behavior.

**Parameters:**

- `action` (str) - Action to perform (default: "view")
  - `"view"` - View current configuration
  - `"update"` - Update configuration
  - `"reset"` - Reset all learning data (use with caution)
  - `"export"` - Export learned patterns
  - `"insights"` - Get learning insights
- `config_key` (str | None) - Configuration key to update (e.g., "learning.enabled")
- `config_value` (str | None) - New value for the configuration key
- `reset_learning` (bool) - If True, reset all learning data (default: False)
- `export_patterns` (bool) - If True, export learned patterns (default: False)
**Description:**

Allows viewing/updating learning settings, resetting learning data, or exporting learned patterns for analysis.

**Returns:**

View action:

```json
{
  "status": "success",
  "action": "view",
  "configuration": {
    "learning": {
      "enabled": true,
      "confidence_threshold": 0.7,
      "min_feedback_count": 5,
      "pattern_retention_days": 180
    },
    "adaptation": {
      "auto_adjust_thresholds": true,
      "learning_rate": 0.1
    }
  }
}
```

Insights action:

```json
{
  "status": "success",
  "action": "insights",
  "insights": {
    "total_suggestions": 125,
    "total_feedback": 87,
    "feedback_rate": 0.70,
    "patterns_learned": 15,
    "most_successful_pattern": {
      "type": "consolidation_for_duplicates",
      "success_rate": 0.92,
      "usage_count": 42
    },
    "least_successful_pattern": {
      "type": "aggressive_splitting",
      "success_rate": 0.45,
      "usage_count": 8
    },
    "confidence_trends": {
      "consolidation": "increasing",
      "splitting": "stable",
      "reorganization": "decreasing"
    }
  }
}
```

---

## Phase 6: Shared Rules Repository

Tools for managing shared rules across multiple projects using git submodules.

### setup_shared_rules

Initialize shared rules repository as git submodule.

**Parameters:**

- `repo_url` (str) - Git repository URL for shared rules (e.g., `git@github.com:org/shared-rules.git`)
- `local_path` (str) - Local path for shared rules folder (default: ".shared-rules")
- `force` (bool) - Force re-initialization even if submodule exists (default: False)

**Description:**

Sets up a shared rules repository that can be used across multiple projects. Rules are stored in a git submodule and automatically synced with other projects using the same repository.

**Returns:**

```json
{
  "status": "success",
  "message": "Shared rules repository initialized successfully",
  "repo_url": "git@github.com:org/shared-rules.git",
  "local_path": ".shared-rules",
  "submodule_added": true,
  "rules_manifest_found": true,
  "categories": ["generic", "python", "swift", "javascript"],
  "total_rules": 25
}
```

---

### sync_shared_rules

Sync shared rules repository with remote.

**Parameters:**

- `pull` (bool) - Pull latest changes from remote (default: True)
- `push` (bool) - Push local changes to remote (default: False)

**Description:**

Synchronizes the local shared rules with the remote repository. Use `pull=True` to get latest changes from other projects, and `push=True` to share your local rule changes with other projects.

**Returns:**

```json
{
  "status": "success",
  "message": "Shared rules synchronized successfully",
  "changes_pulled": {
    "files_updated": 3,
    "files_added": 1,
    "files_removed": 0,
    "commit": "abc123..."
  },
  "changes_pushed": {
    "files_updated": 0,
    "commit": null
  },
  "reindex_triggered": true,
  "current_commit": "abc123..."
}
```

---

### update_shared_rule

Update a shared rule and push to all projects.

**Parameters:**

- `category` (str) - Category name (e.g., "python", "generic", "swift")
- `file` (str) - Rule filename (e.g., "style-guide.md")
- `content` (str) - New content for the rule
- `commit_message` (str) - Git commit message describing the change

**Description:**

Updates a rule in the shared rules repository and commits/pushes the changes so they propagate to all other projects using the same shared rules repository.

**Returns:**

```json
{
  "status": "success",
  "message": "Shared rule updated and pushed successfully",
  "category": "python",
  "file": "style-guide.md",
  "file_updated": ".shared-rules/python/style-guide.md",
  "commit_hash": "def456...",
  "commit_message": "Update Python style guide with new naming conventions",
  "pushed_to_remote": true,
  "propagation_note": "Other projects will receive this update on their next sync"
}
```

---

### get_rules_with_context

Get intelligently selected rules based on task context.

**Parameters:**

- `task_description` (str) - Description of the current task
- `max_tokens` (int) - Maximum tokens to include (default: 10000)
- `min_relevance_score` (float) - Minimum relevance score to include (0.0-1.0, default: 0.3)
- `project_files` (str | None) - Optional comma-separated list of file paths for context detection
- `rule_priority` (str) - Priority strategy (default: "local_overrides_shared")
  - `"local_overrides_shared"` - Local rules take precedence
  - `"shared_overrides_local"` - Shared rules take precedence
- `context_aware` (bool) - Enable intelligent context detection (default: True)

**Description:**

Analyzes the task description and project context to intelligently select the most relevant rules from both shared and local sources. Automatically detects programming languages, frameworks, and task types to load appropriate rules.

**Returns:**

```json
{
  "status": "success",
  "task_description": "Implement JWT authentication for Flask API",
  "context": {
    "detected_languages": ["python"],
    "detected_frameworks": ["flask"],
    "detected_task_types": ["authentication", "api"],
    "confidence": 0.92
  },
  "rules_loaded": {
    "generic": [
      {
        "file": "security.md",
        "source": "shared",
        "relevance_score": 0.95,
        "tokens": 450
      },
      {
        "file": "coding-standards.md",
        "source": "shared",
        "relevance_score": 0.75,
        "tokens": 380
      }
    ],
    "python": [
      {
        "file": "best-practices.md",
        "source": "shared",
        "relevance_score": 0.88,
        "tokens": 520
      },
      {
        "file": "testing-standards.md",
        "source": "local",
        "relevance_score": 0.82,
        "tokens": 400
      }
    ],
    "local_overrides": [
      {
        "file": "auth-guidelines.md",
        "source": "local",
        "relevance_score": 0.98,
        "tokens": 350,
        "overrides": "shared/generic/auth-patterns.md"
      }
    ]
  },
  "total_rules": 8,
  "total_tokens": 2100,
  "token_budget": 10000,
  "utilization": 21.0,
  "merge_strategy": "local_overrides_shared"
}
```

---

## Phase 8: Project Structure Management

Tools for managing standardized `.cortex/` project structure with migration support.

### setup_project_structure

Initialize comprehensive project structure with optional interactive setup.

**Parameters:**

- `project_name` (str | None) - Name of the project
- `project_type` (str | None) - Type of project (web, mobile, backend, library, etc.)
- `primary_language` (str | None) - Primary programming language
- `frameworks` (str | None) - Main frameworks/libraries used
- `use_shared_rules` (bool) - Whether to setup shared rules as git submodule (default: False)
- `shared_rules_repo` (str | None) - Git repository URL for shared rules
- `force` (bool) - Force recreation even if structure exists (default: False)

**Description:**

Creates the standardized `.cortex/` directory structure including:

- `memory-bank/` directory for Memory Bank files
- `synapse/rules/` (or `rules/`) for rules
- `plans/` directory with templates
- `config/` directory for configuration

**Returns:**

```json
{
  "success": true,
  "message": "Project structure created successfully",
  "report": {
    "directories_created": [
      ".cortex/memory-bank",
      ".cortex/synapse/rules",
      ".cortex/plans/templates",
      ".cortex/config"
    ],
    "files_created": [
      ".cortex/memory-bank/projectBrief.md",
      ".cortex/config/structure.json"
    ],
    "shared_rules_setup": false
  },
  "next_steps": [
    "Edit .cortex/memory-bank/projectBrief.md to document your project",
    "Customize rules in .cortex/synapse/rules/"
  ]
}
```

---

### migrate_project_structure

Migrate from legacy structure to standardized `.cortex/` structure.

**Parameters:**

- `legacy_type` (str | None) - Type of legacy structure (auto-detected if not provided)
  - `"doc-mcp-style"` - docs/memory-bank structure
  - `"scattered-files"` - Memory bank files throughout project
- `backup` (bool) - Create backup of existing files before migration (default: True)
- `archive` (bool) - Archive legacy files after migration (default: True)
- `dry_run` (bool) - Preview migration without making changes (default: False)

**Description:**

Migrates from various legacy structures to the standardized format. Supports multiple legacy types with automatic detection.

**Returns:**

```json
{
  "success": true,
  "message": "Migration completed successfully",
  "report": {
    "legacy_type": "doc-mcp-style",
    "backup_created": true,
    "backup_path": "/path/to/project/.cortex-backup-20251225",
    "files_migrated": {
      "knowledge": 7,
      "rules": 3,
      "plans": 5
    },
    "files_archived": {
      "old_memory_bank": 7
    },
    "structure_created": true
  },
  "next_steps": [
    "Review migrated files in .cortex/memory-bank/",
    "Update any broken links using validate_links()",
    "Archive old structure if everything looks correct"
  ]
}
```

---

### check_structure_health

Analyze project structure health and provide recommendations.

**Parameters:**

**Description:**

Checks:

- All required directories exist
- Symlinks are valid and not broken
- Configuration file exists and is valid
- Files are organized properly
- No orphaned or misplaced files

**Returns:**

```json
{
  "success": true,
  "health": {
    "score": 85,
    "grade": "B",
    "status": "good",
    "checks": [
      {
        "name": "Required directories",
        "passed": true,
        "message": "All required directories exist"
      },
      {
        "name": "Symlinks",
        "passed": true,
        "message": "All symlinks are valid"
      },
      {
        "name": "Configuration",
        "passed": true,
        "message": "Configuration file is valid"
      },
      {
        "name": "File organization",
        "passed": true,
        "message": "Files are properly organized"
      },
      {
        "name": "Orphaned files",
        "passed": false,
        "message": "Found 2 misplaced files",
        "details": ["old-file.md in root", "temp.md in .cortex/memory-bank/"]
      }
    ],
    "issues": [
      {
        "severity": "warning",
        "category": "organization",
        "message": "Found 2 misplaced files",
        "files": ["old-file.md", ".cortex/memory-bank/temp.md"],
        "recommendation": "Move to appropriate directory or archive"
      }
    ],
    "recommendations": [
      "Move misplaced files to correct locations",
      "Run cleanup_project_structure() to automate cleanup"
    ]
  },
  "summary": "Structure is in good health with minor issues",
  "action_required": false
}
```

**Health Grades:**

- A (90-100): Excellent
- B (80-89): Good
- C (70-79): Fair
- D (60-69): Poor
- F (0-59): Critical

---

### cleanup_project_structure

Perform automated housekeeping on project structure.

**Parameters:**

- `actions` (list[str] | None) - List of actions to perform (all if not specified)
  - `"archive_stale"` - Archive stale plans
  - `"organize_plans"` - Organize plans by status
  - `"fix_symlinks"` - Fix broken symlinks
  - `"update_index"` - Update metadata index
  - `"remove_empty"` - Remove empty directories
- `stale_days` (int) - Days of inactivity before considering plan stale (default: 90)
- `dry_run` (bool) - Preview actions without making changes (default: True)

**Description:**

Performs automated maintenance tasks to keep the structure clean and organized.

**Returns:**

```json
{
  "success": true,
  "message": "Cleanup completed successfully",
  "report": {
    "dry_run": false,
    "actions_performed": {
      "archive_stale": {
        "plans_archived": 3,
        "files": [
          "old-feature-plan.md",
          "abandoned-refactor.md",
          "obsolete-research.md"
        ]
      },
      "organize_plans": {
        "plans_moved": 5,
        "active_to_completed": 2,
        "completed_to_archived": 3
      },
      "fix_symlinks": {
        "symlinks_fixed": 1,
        "broken_symlinks_removed": 0
      },
      "update_index": {
        "entries_updated": 15,
        "stale_entries_removed": 2
      },
      "remove_empty": {
        "directories_removed": 2
      }
    },
    "total_changes": 11
  }
}
```

---

### get_structure_info

Get current project structure configuration, paths, and status. No parameters (project root resolved internally).

**USE WHEN:** Resolving memory bank/plans/rules paths, checking structure health, or discovering project layout at session start.

**EXAMPLES:** 'get structure info', 'show structure paths', 'get memory bank path'.

**Description:** Returns structure version, configured paths (memory_bank, plans, rules, config, reviews), configuration, existence flags, and health summary.

**Returns:**

```json
{
  "success": true,
  "structure_info": {
    "version": "1.0.0",
    "root": "/path/to/project",
    "paths": {
      "memory_bank": ".cortex/memory-bank",
      "plans": ".cortex/plans",
      "rules": ".cortex/synapse/rules",
      "config": ".cortex/config"
    },
    "configuration": {
      "project_name": "My Project",
      "project_type": "web",
      "primary_language": "python",
      "use_shared_rules": true,
      "shared_rules_repo": "git@github.com:org/shared-rules.git"
    },
    "statistics": {
      "knowledge_files": 7,
      "local_rules": 5,
      "shared_rules": 25,
      "active_plans": 3,
      "completed_plans": 12,
      "archived_plans": 45
    },
    "health": {
      "score": 85,
      "grade": "B",
      "status": "good"
    }
  },
  "message": "Structure information retrieved successfully"
}
```

### cortex://project/root (resource)

Idempotent MCP resource that returns the resolved project root path. Single recommended entry point for obtaining project root via MCP; use instead of parsing `get_structure_info` / `cortex://structure/info` when only the root path is needed.

**URI:** `cortex://project/root`

**Method:** GET (resource read).

**Returns:**

```json
{
  "project_root": "/absolute/path/to/project"
}
```

Repeated reads in the same context return the same path (idempotent). Resolution uses the same logic as tools (MCP roots when available, else current working directory / script-based fallback).

---

## Phase 5 Evaluation Tools

Tools for evaluating MCP tool behavior, analyzing error patterns, and running optimization workflows. Used for quality assurance and session optimization.

### run_tool_evaluation

Run the evaluation suite for MCP tools and return metrics.

**Parameters:**

- `task_ids` (list[str] | None) - Optional list of task IDs to run; if omitted, all tasks from `.cortex/evals/tasks` are loaded
- `ctx` (MCPContext | None) - MCP context (injected by server)

**Returns:** JSON string with `status`, `project_root`, `tasks_loaded`, `generated_at`, `cache_file`, `suite`, `analysis`, and `dashboard_path`. Results are also written to `.cortex/.cache/evals/last_suite.json` and a dashboard at `.cortex/.cache/evals/dashboard.md`.

---

### tool_error_pattern_analysis

Analyze aggregated error patterns from the latest evaluation suite. Writes a compact payload to `.cortex/.cache/evals/error_patterns.json`.

**Parameters:**

- `ctx` (MCPContext | None) - MCP context (injected by server)

**Returns:** JSON string with top error patterns and summary statistics.

---

### get_session_tool_anomalies (removed from tool list)

**Pruned.** This tool is no longer in the MCP tool list. Use **`query_usage(query_type="anomalies", hours=24)`** for the same behavior. See [tool-optimization-mapping](../architecture/tool-optimization-mapping.md).

---

### run_tool_optimization_workflow (removed from tool list)

**Pruned.** This tool is no longer in the MCP tool list. For usage-based optimization use **`query_usage(query_type="unused")`** and **`query_usage(query_type="recommendations")`** and the workflow in [tool-optimization-baseline](../architecture/tool-optimization-baseline.md). See [tool-optimization-mapping](../architecture/tool-optimization-mapping.md).

---

## Phase 58: Multi-Agent Task Locking

Tools for coordinating multiple agents via task locks. Use when multiple sessions or agents may work on the same project to avoid conflicting edits.

### claim_task_lock

Claim an exclusive lock on a task (by task_id). Fails if the task is already locked by another session.

**Parameters:**

- `task_id` (str) - Unique task identifier
- `session_id` (str) - Session claiming the lock
- `ctx` (MCPContext | None) - MCP context (injected by server)

**Returns:** JSON with `status` ("success" | "error") and lock details or error message.

---

### release_task_lock

Release a previously claimed task lock.

**Parameters:**

- `task_id` (str) - Task identifier
- `session_id` (str) - Session that holds the lock
- `ctx` (MCPContext | None) - MCP context (injected by server)

**Returns:** JSON with `status` and confirmation or error.

---

### list_active_task_locks

List all currently active task locks (read-only).

**Parameters:**

- `ctx` (MCPContext | None) - MCP context (injected by server)

**Returns:** JSON with list of active locks (task_id, session_id, etc.).

---

### check_task_availability

Check whether a task is available (not locked) or locked by another session.

**Parameters:**

- `task_id` (str) - Task identifier
- `ctx` (MCPContext | None) - MCP context (injected by server)

**Returns:** JSON with `available` (bool) and optional `locked_by` session id.

---

## Health-Check Analysis

Tools for analyzing prompts, rules, and MCP tools for merge and optimization opportunities.

### analyze_health_check

Analyze prompts, rules, and/or MCP tools for merge and optimization opportunities.

**USE WHEN:** User wants health-check analysis of prompts, rules, or tools; merge/optimization suggestions; dependency mapping.

**Parameters:**

- `analysis_type` (Literal["prompts", "rules", "tools", "all"]) - What to analyze (default: "all")
- `similarity_threshold` (float) - Similarity threshold 0.0–1.0 (default: 0.75)
- `include_dependencies` (bool) - Include prompt/rule dependency maps (default: true)
- `validate_quality` (bool) - Run quality validation on merge opportunities (default: true)
**Returns:** JSON string with `status`, `analysis_type`, `prompts`, `rules`, `tools`, `recommendations`, and optionally `prompt_dependencies` and `rule_dependencies`.

**See:** [Health-Check API](health-check.md) and [Health-Check Guide](../guides/health-check.md).

---

## Legacy Tools

Legacy tools maintained for backward compatibility.

### get_memory_bank_structure

Get a detailed description of the Memory Bank file structure.

**Parameters:** None

**Description:**

Returns a description of the recommended Memory Bank structure and file organization.

**Returns:**

String with structure description:

```text
Memory Bank Structure:

memory-bank/
├── projectBrief.md - Foundation document
├── productContext.md - Product context
├── activeContext.md - Completed work only (summaries of done work)
├── systemPatterns.md - Architecture
├── techContext.md - Technical details
├── progress.md - Development progress
└── roadmap.md - Future/upcoming work only (when work is done, move to activeContext)

Responsibilities: activeContext = completed work; roadmap = future work; no overlap.
Each file serves a specific purpose in maintaining context for AI assistants...
```

---

### generate_memory_bank_template

[LEGACY] Generate a template for a specific Memory Bank file.

**Parameters:**

- `file_name` (str) - The name of the file to generate a template for (e.g., "projectBrief.md")

**Description:**

**NOTE:** This tool is legacy. For new projects, use `initialize_memory_bank()` instead, which creates all files at once with proper metadata tracking.

Returns a template for the specified file.

**Returns:**

String with template content:

```markdown
# Project Brief

## Overview

[Brief description of the project]

## Goals

[Key objectives and goals]

## Scope

[What's in scope and out of scope]
...
```

---

### analyze_project_summary

Analyze a project summary and provide suggestions for Memory Bank content.

**Parameters:**

- `project_summary` (str) - A summary of the project

**Description:**

Analyzes a project description and suggests what should go into each Memory Bank file.

**Returns:**

```json
{
  "status": "success",
  "suggestions": {
    "projectBrief.md": [
      "Include project goals and objectives",
      "Define scope and boundaries",
      "List key stakeholders"
    ],
    "productContext.md": [
      "Describe target users",
      "Explain problem being solved",
      "Outline solution approach"
    ],
    "techContext.md": [
      "List technologies used",
      "Document architecture decisions",
      "Note development setup requirements"
    ]
  }
}
```

---

## Thinking

Unified thinking tool: lightweight by default, full sequential mode when optional params are provided.

### think

Think about something. Lightweight by default; use optional params for full sequential mode (thought history, revisions, branches).

**LIGHTWEIGHT (default):** Pass only `thought`. Returns `{status, thought_number}`. Use for quick deliberation.

**FULL MODE:** Pass `thought_number`, `total_thoughts`, `next_thought_needed`. Returns full state with camelCase keys. Use for multi-step planning, revisions, branches.

**USE WHEN:** Analyzing tool outputs, checking policy compliance, planning multi-step operations, or formal multi-step reasoning (refactoring plans, debugging tests, designing APIs).

**Parameters:**

- `thought` (str) - Current thinking step (required)
- `thought_number` (int | None) - Current thought index, 1-based (optional; omit for lightweight)
- `total_thoughts` (int | None) - Estimated total thoughts (optional; omit for lightweight)
- `next_thought_needed` (bool | None) - Whether another thought is needed (optional; omit for lightweight)
- `is_revision` (bool) - This thought revises previous thinking (optional, default: false)
- `revises_thought` (int | None) - Which thought number is being revised (optional)
- `branch_from_thought` (int | None) - Branching point thought number (optional)
- `branch_id` (str | None) - Branch identifier when branching (optional)
- `needs_more_thoughts` (bool) - More thoughts needed than estimated (optional, default: false)

**Returns:**

Lightweight: `{status: "thought_logged", thought_number: N}`. Full mode: JSON with `thoughtNumber`, `totalThoughts`, `nextThoughtNeeded`, `branches`, `thoughtHistoryLength` (camelCase).

---

## Error Handling

All tools follow consistent error handling:

### Success Response

```json
{
  "status": "success",
  ...
}
```

### Error Response

```json
{
  "status": "error",
  "error": "Error message describing what went wrong",
  "error_type": "FileNotFoundError",
  "details": {
    "file": "missing-file.md",
    "attempted_path": "/path/to/memory-bank/missing-file.md"
  }
}
```

### Common Error Types

- `FileNotFoundError` - Requested file doesn't exist
- `FileConflictError` - File was modified externally during operation
- `FileLockTimeoutError` - Couldn't acquire file lock (file in use)
- `CircularDependencyError` - Circular transclusion detected
- `MaxDepthExceededError` - Transclusion nesting too deep
- `ValidationError` - Invalid input parameters
- `MigrationFailedError` - Migration process failed
- `GitConflictError` - Git operation conflict

---

## Reviewed project decision history

Use the existing `manage_file(operation="memory_timeline")` operation with
`content` containing a JSON object such as
`{"subject":"example","category":"decision","as_of":"2026-02-01"}`.
The [reviewed decision source and validity rules](../development/reviewed-temporal-decisions.md)
define the explicit Git-backed history and explain `review_issues`.
Reviewed records expose `record_id`, `source_sha256`, and `recorded_on`.
Legacy status/dependency observations remain distinct.

## See Also

- [Architecture Documentation](../architecture.md) - System architecture details
- [API Modules Reference](modules.md) - Module-level API documentation
- [Configuration Guide](../guides/configuration.md) - Configuration options
- [Troubleshooting Guide](../guides/troubleshooting.md) - Common issues and solutions
