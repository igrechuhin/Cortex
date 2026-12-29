# End-to-End Workflows

## Run the workflow demos

From the Cortex repository root, use a development environment with the
project dependencies, Node.js and the project Synapse submodule installed.
Run this command to see the decisions in the table.

```sh
.venv/bin/python -B -m tests.workflows.walkthrough
```

The demo creates temporary projects and runs the shipped workflow scripts
with scripted replies. It simulates agent work, roadmap registration, Git,
host approval and Swift tool output. It never calls a live model, contacts a
remote service, stages files, commits or pushes. The slash commands below
describe the corresponding **live** actions. Run the demo command above to
try them safely. A real Commit requires your explicit authorization.

| Task | Command or fixture input | Expected demo output |
| --- | --- | --- |
| [Create a plan](#create-a-plan) | `/cortex:plan Example` | `status=success` |
| [Preview the plan](#preview-the-plan) | `/cortex:do --preview` | `selected_plan=example` |
| [Implement the plan](#implement-the-plan) | `/cortex:do` | `plan=archived calls=8` |
| [Preview the commit](#preview-the-commit) | `/cortex:commit --preview` | `scope=staged tests=yes` |
| [Commit locally](#commit-locally) | `/cortex:commit` | `commit=sha@tree-a calls=3` |
| [Check readiness](#check-readiness) | `pipeline_handoff(operation="diagnose")` | `adapter=python` |
| [View the timeline](#view-the-timeline) | `pipeline_handoff(operation="timeline", pipeline="implement", data=target)` | `select=completed code=interrupted` |
| [Inspect the interruption](#inspect-the-interruption) | `pipeline_handoff(operation="inspect", pipeline="implement", data=target)` | `state=interrupted` |
| [Resume the run](#resume-the-run) | `pipeline_handoff(operation="resume", pipeline="implement", data=target)` | `same_run=yes retries=2` |
| [Start a fresh run](#start-a-fresh-run) | `pipeline_handoff(operation="rerun", pipeline="implement", data=grant)` | `new_run=yes phases=0` |
| [Select tests](#select-tests) | `Sources/Core/Core.swift` | `scope=affected targets=CoreTests` |
| [Reuse test evidence](#reuse-test-evidence) | `Phase A and final with unchanged inputs` | `source=fedcba654321 final_tests=0` |
| [Fall back to all tests](#fall-back-to-all-tests) | `Package.swift` | `scope=full reason=project-configuration-or-root-input` |

The demo prints stable fields from actual responses and fixture traces.
Each row links to a check you can repeat. The regular Cortex quality gate
runs the [walkthrough tests](../../tests/workflows/test_walkthrough.py),
including two independent runs and deliberately broken examples.

### Create a plan

The scripted planner names the task **Example** and asks for one change
to `example.py`. The fixture calls `plan(operation="create")` with the
[prepared Markdown](../../tests/workflows/walkthrough.py) and slug `example`.
Check that the returned file exists before the fixture simulates the
roadmap entry. In a live project, Plan uses `plan(operation="register")`
to make the task eligible for selection.

### Preview the plan

Send `pipeline_handoff(operation="preview", pipeline="implement")`.
Look for the slug in `selected_plan`. A preview grants no authority.
Do checks the current queue again when it starts.

### Implement the plan

Follow the simulated selection, implementation, review, finalization,
verification, fixes, cleanup and post-prompt hook. Look for eight agent
calls, a clean review and the archived plan in the synthetic artifacts.
A passing implementation alone leaves review and finalization outstanding.

### Preview the commit

Send `pipeline_handoff(operation="preview", pipeline="commit")`.
The fixture supplies a staged Python source change. Verify that the scope
is staged and `checks` includes `tests`. The preview cannot establish
whether a future test receipt will qualify for reuse.

### Commit locally

The scripted preparation returns tree `tree-a` and a checkpoint. Checks
return a simulated local commit `sha` for the same tree. Confirm the three
calls in order, Preparation → Checks → Cleanup. The synthetic identifier
`sha@tree-a` is only a fixture observation. Publishing is a separate decision.

### Check readiness

On a live connection, read [connection health](../api/tools.md#inspect-workflow-readiness)
before you request `diagnose` or `contract`. For an initialized Python MCP
session, this example checks the required operation without a workflow write.

```python
from cortex.workflow_client import WorkflowRequirements, require_runtime

required = WorkflowRequirements(handoff=frozenset({"diagnose"}))
runtime = await require_runtime(session, required)
```

To **start a run**, use the same session. This call checks the client’s
phase contracts and required operations before it sends `init`.

```python
from cortex.workflow_client import start_workflow

reply = await start_workflow(session, "implement", operations=frozenset({"diagnose"}))
```

Pass `build=` or `revision=` from a trusted release when you require a pin.
A missing pin, missing capability or incompatible contract stops the call.
If an older server omits `runtime` or reports an unknown operation, check the
Cortex executable in this project's MCP configuration. Reconnect to a
compatible build and repeat the check. Transport can still be healthy.

Find the `quality adapter` entry in `findings`. The fixture supplies a
`pyproject.toml` so the reported adapter should be Python. Check other
requirements separately. Discovering an adapter does not prove that its
executables are available.

### View the timeline

For the recovery examples, use the execution identifier returned by
`pipeline_handoff(operation="init", pipeline="implement", data={"workflow":{"retry_limit":2}})`.
Set `target` to `{"run_id":"<returned run_id>"}`, replacing the placeholder.
The fixture records successful selection, starts the code phase with a
declared output and simulates a stopped worker before that output exists.
Check the two attempts in order. A missing history index means the requested
timeline is unavailable.

### Inspect the interruption

Read `recovery_state` using the original `target`. Check for `interrupted`.
Inspection leaves ownership and recorded work alone. The following examples
use equivalent interruptions to compare two independent choices.

### Resume the run

Use the original `target` when the inputs still match and the previous
effect is reconciled. Verify `resumable`, the same `run_id`, completed
selection and two remaining retries. This returns a continuation decision.
Starting the next attempt is a separate action. If refused, read `reason`
and reconcile the reported problem before proceeding.

### Wait for an operator decision

A workflow can pause after a completed step. Send `pipeline_handoff` with
`operation="decision"` and the current pipeline. For example, after selecting
scope `example` in Implement, use this data with the execution ID from `init`.

```json
{
  "command": "wait",
  "run_id": "<execution ID>",
  "action": "review",
  "scope": "example",
  "approve_phase": "review",
  "revision_phase": "code",
  "inputs": {
    "materials": ["candidate.md"],
    "expires_at": "2099-01-01T00:00:00Z"
  }
}
```

Choose a real expiry and two unpublished phases. The server binds the selected
plan, scope, attempt, execution inputs and route to the request. For a child
gate, include `parent_run_id` and `parent_phase` from a different pipeline
owned by the same session. The parent stays paused during child revisions.
Use `operation="preview"` with `{"wait": <the same request>}` to check the
route without claiming a run or creating a decision.

Wait starts only after workers have stopped. The checkpoint and request
commit together. No worker lease remains held by the pause. A pause freezes
active timeout and retry budgets. Absolute deadlines, file, dependency,
authority and candidate checks stay in force. Use `inspect` and `timeline`
by execution ID for passive recovery. They retain the request identity
and omit private comments. Ordinary result writes cannot release a gate.

Pass the returned `subject` and `request_id` with `command="submit"` to
import a protected host response as described in the
[MCP reference](../api/tools.md). Then send `command="continue"`, `run_id`
and `request_id` on the original pipeline. The server reclaims the exact run,
rechecks its evidence and records the chosen branch with the single-use
receipt in one transaction. Only a response with `dispatched=true` starts
the selected handler. Repeating a call reconciles the record without
issuing a second dispatch. The handoff never publishes an external effect.

| State | Next action |
| --- | --- |
| `waiting_for_decision` | Leave pending or replace stale review evidence with `command="replace"` and the same IDs. Supply matching `inputs` with a new expiry if needed. The replacement retains the round. |
| `pending` after approval | Run only `next_phase` under its existing permissions. Reconcile interrupted effects with the normal recovery checks. |
| `revision_requested` | The authenticated revision handler receives any private feedback once. Publish its result and use `command="resubmit"` with the same IDs for a new ID and round. |
| `rejected` | The branch ends. Rejection performs no publication or rollback. |

If a reply was lost, inspect the gate and reconcile any missing effect
evidence before proceeding. A separate `rerun` needs its own authorization
and starts without the prior review. Commit, push and deployment still
require independent permission.

### Start a fresh run

Use `grant = {"run_id":"<returned run_id>","scope":"new","approval_id":"grant"}`.
The fixture first checks that the request fails without a grant, then
simulates a matching host policy. A live run needs an independently
authorized scope. Verify the new ID differs and the phase map is empty.
The old run retains its own evidence.

### Select tests

The simulated Swift package has two test targets. Only `CoreTests` depends
on `Core`. With the single source change shown above, check the proposed
target before execution. Actual selection also depends on discovery and
coverage evidence.

### Reuse test evidence

The Swift fixture simulates a successful complete Phase A suite with 92%
coverage, an unchanged fingerprint and the same owner. Check the source job
in `reused_test_evidence` and confirm zero tests ran in the final phase.
Other checks still run. Any change to the inputs requires fresh evidence.

### Fall back to all tests

Change the manifest instead of a single source. The impact decision must
say `full` and identify a configuration or root input. The earlier narrow
scope cannot apply to an edit that could change the dependency graph.

## Live workflow references

Start with `session()` and the `cortex://context` and `cortex://rules`
resources. Check the [MCP tool reference](../api/tools.md) for argument
formats and recovery limits. Review [link maintenance during plan moves](../api/tools.md#link-maintenance-during-plan-moves)
and [archive link repair](../api/tools.md#planoperationrepair_archive_links)
if a plan changes location. Use `run_docs_gate()` to verify roadmap sync.

## Compatibility settings for tool-only clients

Tool-only clients can opt into resource/prompt wrappers in `.cortex/config/optimization.json`:

- `tool_compat.expose_resources_as_tools` (default `false`) enables `ResourcesAsTools`.
- `tool_compat.expose_prompts_as_tools` (default `false`) enables `PromptsAsTools`.

Keep both off for standard MCP clients to avoid unnecessary tool-list expansion.

## Code Quality Workflow

**Goal** — Resolve the requested quality, test, coverage, or documentation issue.

Use Cortex Fix to verify the working inputs with `run_quality_gate()`.
The requested scope determines which checks run. Markdown-only work uses
Cortex rumdl and applicable docs validation without a build or test suite.
Source scopes run independent formatting, lint, Markdown, and structural checks
before applicable documentation checks, type and build checks, and the full suite.

Submodule-first routing applies when submodules have local changes. Use the
Fix input probe, or inspect the checkout with `git submodule foreach` for an
equivalent read-only diagnosis. Bind each dirty submodule and run its Fix loop
first. Keep its local changes and preserve the requested scope.

When `status` is `running`, poll the same job on the same native MCP
connection. Stop on the first terminal blocking check. Repair the one
diagnostic with the appropriate agent and restart all applicable checks after
confirming the working inputs changed. The agent does not run a second gate.
Stop after repeated inputs, an unrepairable blocker, or max 3 attempts. Fix
leaves staging, commit creation, and publication outside its scope.

Apply these integrity NO-GO safeguards while repairing:

- Never introduce duplicate function/class definitions.
- Never use `TYPE_CHECKING` workarounds or introduce circular imports.
- Never leave syntax-invalid Python.
- Post-fix validation for changed Python modules uses the project interpreter.
  Check syntax with `.venv/bin/python -m py_compile <module_path>` and test
  importability with `PYTHONPATH=src .venv/bin/python -c "import <module_import_path>"`.
  Using any other interpreter is a critical error.
- If an attempt introduces regressions, roll back that attempt and preserve
  unrelated work.

For coverage below threshold with zero failing tests, `@fix-coverage` uses
`coverage_gaps` and the measured test result supplied by the coordinator.
Coverage repair is available through the all and coverage targets. Standalone
quality and tests report the coverage blocker without expanding their repair scope.
Report measured `final_coverage`, `coverage_delta`, and `tests_added` where
applicable, or a concrete `blocker_reason`. Record the effective threshold from
the verified worker. A missing measurement does not establish coverage success.
