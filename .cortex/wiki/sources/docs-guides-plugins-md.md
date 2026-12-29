# Cortex local plugins

Cortex assembles host-native local packages from a built wheel and canonical
Synapse sources. No marketplace publication, user-configuration installer, or
second orchestration engine is involved. The package never copies project state.

## Build

From a Cortex checkout with Synapse initialized:

```sh
uv build --wheel
uv run python -m cortex.setup.plugin_package \
  --synapse .cortex/synapse --docs docs \
  --wheel dist/cortex-1.2.0-py3-none-any.whl \
  --output /absolute/path/to/new-cortex-packages
```

The output directory must not exist. This deliberately prevents overwriting
customized installations. Each `claude/` and `codex/` directory is a standalone
local marketplace with `plugins/cortex/`. Both contain the wheel, canonical
Synapse content, report template, and generated skills. Build again from the same
inputs to reproduce the file contents; generated packages are not hand-maintained.

Claude uses `.claude-plugin/plugin.json`; Codex 0.153.4 uses
`.codex-plugin/plugin.json`. That Codex release explicitly skips hooks in portable
`plugin.json` packages. Its native MCP loader also does not interpolate plugin-root
variables, so the generated Codex MCP and startup commands use an absolute local
wheel URI. The URI escapes characters that the package resolver would otherwise
interpret as requirement syntax. Claude normally expands its plugin-root variable;
for paths that need this escaping, the local package uses the same absolute URI.
**Keep the generated marketplace directory in place while installed.** To relocate
an absolute-URI package, rebuild and reinstall from the new path.
This is local packaging, not a relocatable published-marketplace artifact.

Runtime prerequisites: `uv` on the host PATH, Python 3.13 or later (uv can acquire
it), and access to resolve the wheel's declared dependencies on first launch.
The bundled launcher uses `uv tool run --from <bundled-wheel> python -m
cortex.setup.plugin_server`, binding Cortex to the host's working directory before
server registration. It does not change into the package, search for a developer
checkout, or require a project `.venv`.

For explicitly agreed uv storage, the assembler accepts the optional pair
`--uv-cache-dir /absolute/agreed/cache --uv-tool-dir /absolute/agreed/tools`.
Omitting both preserves the existing launch defaults. Relative paths, control
characters, incomplete pairs, and overlapping directories are rejected before
distribution output is created. This opt-in command prefix requires a POSIX host.
Both generated MCP environment values and the `SessionStart` command select the
same literal directories; the latter uses the standard `env` program with quoted
assignments. No hook `env` field is
invented. Review the new distribution and paths before installing it through the
existing host trust process; assembly only creates a fresh distribution.

The repository integration fixture uses disposable cache, tools, home, config,
and Python-discovery state. It checks real `uv cache dir` and `uv tool dir`, builds
a real wheel using the installed build backend, and exercises generated MCP and
`SessionStart` commands in synthetic workspaces. Runtime proof records the actual
uv version. This repository verification run used standalone uv/uvx 0.13.8. These command
tests do not claim installation or trust review inside a live host. A cold GitHub
entry-point experiment is separate from proof of the unpublished local wheel.

Initialize Cortex memory in each target workspace with the
existing Cortex setup workflow before expecting lifecycle persistence. Packages
supply read-only procedures, not a replacement project configuration.

## Verify a distribution

Use the original assembly wheel and source checkout as trusted inputs. Keep the
Synapse submodule at its recorded revision. Run this command before installing
or promoting a candidate. Supply the original pair of uv directory flags if the
assembler used them.

```sh
uv run python -m cortex.setup.plugin_verification \
  --source . --wheel dist/cortex-1.2.0-py3-none-any.whl \
  --output /absolute/path/to/new-cortex-packages
```

The verifier compares the source and wheel contents and checks each declared
workflow against a client scenario. It checks both catalog entries, manifests,
hooks, skills, Synapse assets and report templates. It resolves the actual
startup and MCP wheel references separately, including escaped absolute URIs.
The probe starts the generated MCP command in a temporary workspace with its
own home, host settings and uv storage. The probe uses the same workflow package
reference as the host. Claude expands the installed root even when its wheel
uses an absolute URI. Codex retains the original marketplace URI.
Resolving dependencies may require
network access. The probe reads connection health before any workflow write.
Startup hook text is checked without executing the shell command.

The command exits zero only when every requested host passes. Each JSON verdict
reports the source and Synapse revisions, inventory fingerprint, expected and
observed build digests, package and launch checks, health and compatibility.
A healthy older server can still lack the required operations or phase contracts.
On any missing or mismatched evidence, keep the current installation, inspect the
reported component, rebuild from the intended inputs and repeat verification.

To check an installed copy independently, retain the original marketplace as
`--output` and add `--host codex --installed /absolute/path/to/cached/cortex`
or `--host claude --installed /absolute/path/to/cached/cortex`. Supply the
plugin root containing `.mcp.json`. An absolute URI can still point outside
that copy. The check leaves the installation and host configuration untouched.
It does not grant trust or change an already running session.

For programmatic use, capture `PluginInventory.capture(source, wheel, directories)`
before assembly. Await `verify_distribution(inventory, output)` from
`cortex.setup.plugin_verification` and require both host verdicts to be
`verified`. Use `initial_verdict` and `verify_server` to check an existing
initialized session against the same inventory. The ordinary Cortex test gate
exercises the inventory, independent failure cases and both generated servers.

## Automatic Git updates

This optional POSIX setup binds one private installation to an existing
Cortex checkout. Start in that checkout on `main` with the canonical
`https://github.com/igrechuhin/Cortex` origin and its pinned Synapse
submodule. Keep the checkout's development environment ready for
`make check`. Use the original **marketplace output** containing both
working host packages. Keep the old marketplace for recovery.

Build a bootstrap wheel containing the updater once. Set `source`, `original`
and `home` to your own absolute paths. Choose a new private directory for
`home` outside every project and plugin cache. Its parent must already exist.

```sh
source=/absolute/path/to/Cortex
original=/absolute/path/to/working-marketplaces
home="$HOME/.local/share/cortex-managed"
cd "$source"
uv build --wheel --out-dir "$source/dist"
bootstrap="$source/dist/cortex-1.2.0-py3-none-any.whl"
uv run python -m cortex.setup.updates --home "$home" setup \
  --source "$source" --package "$original" --bootstrap "$bootstrap"
```

Use the wheel filename printed by the build. Setup checks the original
generated launch references and settings, retains the working wheel and
writes fresh marketplaces under `$home/marketplaces/{claude,codex}`. It
also accepts the preceding fixed launcher when its only missing setting is
`CORTEX_WORKFLOW_PACKAGE`. Managed Claude launches use the installed plugin
root and Codex launches use the managed marketplace URI. Setup preserves
the original package for comparison. Changes to static assets still require
review. Custom launcher changes or inconsistent wheel and uv settings
prevent enrollment.
No host configuration or cache is edited. Use the marketplace replacement
and installation instructions below for **both hosts** with these new paths.
Review hooks through the host, then reconnect. Until the new registration
actually runs, older pinned commands continue using their original wheel.

Each managed MCP launch can schedule one detached update. It uses the bound
checkout regardless of the current workspace. Checks are normally 15 minutes
apart. A failure retries on a later launch after one minute, doubling up to
one hour. Each noninteractive Git operation has a 15-second deadline.
Checks compare the exact remote `refs/heads/main` commit even if the package
version stays the same. A busy checkout, local edits, staged or untracked
files, local commits ahead, divergence, an unexpected branch or remote, or a
moving target defers the update. No branch switch or automatic stash occurs.
A clean update advances by fast-forward, runs local checks and builds a
fresh wheel. Both distributions must pass asset and live MCP verification.

### Review changed pins and host packages

A changed Synapse pin stops the updater before the merge. A change to
cached assets, hooks or launcher policy stops it after assembly. In both
cases the working wheel stays active and there is no pending launch. The
status command shows the actual checkout, target, request ID, digest,
previous and proposed values, affected host components and required action.
Only enrolled installations whose bootstrap contains this review support
can run the new flow.

1. Find the matching `managed_update` request in the source project's
   [operator queue](../api/tools.md). Check the installation, target and
   change details against the retained evidence. Use the queue's
   `respond` command to import the independently attested answer.
2. For a pin change, review the submodule independently. Bring the clean
   checkout and Synapse to the exact reviewed revisions yourself. The
   updater never checks out a different submodule. Assembly may then
   produce a separate request for changed host assets.
3. For a host change, inspect the sealed wheel and both host packages.
   Locate the candidate directory using the parent of
   `review.proposal.candidate.wheel` in the private `installation.json`.
   Use its `managed/claude` and `managed/codex` marketplaces with the
   documented host interfaces below. Verify trust and reinstall on both
   hosts. The updater prepares these files without changing host settings,
   installing them or accepting hooks.
4. Have the administrator verify the completed actions independently.
   The protected JSON array at `/etc/cortex-update-prerequisites.json`
   uses the same ownership requirements as the decision policy. Each
   record requires canonical absolute `project_root` and `installation`
   paths, `request_digest`, timezone-aware `expires_at` and the exact
   `reviewed_pin`. For a host change it also needs the matching
   `managed_policy` digest and both `trusted` and `reinstalled` arrays,
   each containing `claude` and `codex`. Leave the evidence in place
   until promotion. A decision alone cannot grant these permissions.

Leave a review pending to defer it. The normal 15-minute checks observe
the remote ref without fetching or assembling the same waiting package.
A request expires after 30 days. New targets or changes to reviewed
material invalidate prior answers. A rejection or revision request keeps
the current release active until the subject changes. Pause stops checks
and promotion. Resolve missing evidence and resume to retry safely.

### Verify promotion and recovery

The next managed connection checks the actual responding server before
promoting the shared launch target. Existing processes retain their loaded
build. A failed or interrupted startup restores the last verified package.
A failed build retries even when the local checkout already advanced.
Recovery leaves Git history unchanged. Keep the bootstrap wheel and the
installation directory in place. To return to fixed launchers, pause checks
and reinstall the original marketplaces through each host.

```sh
uv tool run --from "$home/$(basename "$bootstrap")" python -I -m cortex.setup.updates --home "$home" status
uv tool run --from "$home/$(basename "$bootstrap")" python -I -m cortex.setup.updates --home "$home" pause
uv tool run --from "$home/$(basename "$bootstrap")" python -I -m cortex.setup.updates --home "$home" resume
```

Pause suppresses new checks and promotion without stopping live sessions.
Resume allows the next eligible launch to check again. The status command
and the managed server's `cortex://health/connection` resource show active,
available, checked-out, pending and previous revisions, the last outcome
or deferral reason, pause state and the next eligible check time in Unix
seconds. Unknown fixed-wheel revisions remain null. The runtime revision
reports what this connection loaded, which can differ from the current
installation after a later promotion.

## Install and discover

For isolated verification, set `CLAUDE_CONFIG_DIR` or `CODEX_HOME` to a disposable
configuration directory for every corresponding command. Do not point smoke tests
at real user configuration. Authentication is a separate prerequisite for actual
model invocation.

Claude Code:

```sh
claude plugin validate /absolute/path/to/new-cortex-packages/claude/plugins/cortex
claude plugin marketplace add /absolute/path/to/new-cortex-packages/claude
claude plugin install cortex@cortex-local
claude plugin details cortex@cortex-local
```

Commands are `/cortex:plan`, `/cortex:do`, `/cortex:review`, and `/cortex:commit`.
For temporary development loading, use
`claude --plugin-dir /absolute/path/to/claude/plugins/cortex`.

Codex:

```sh
codex plugin marketplace add /absolute/path/to/new-cortex-packages/codex
codex plugin add cortex@cortex-local
codex plugin list
```

Open native skill discovery and select the Cortex `plan`, `do`, `review`, or
`commit` skill. Codex uses skill invocation rather than promising Claude slash
syntax. Review and trust plugin hook definitions in `/hooks`; plugin installation
alone does not grant hook trust. Do not bypass this review for ordinary installs.

Skills contain canonical Markdown, not handwritten workflow copies. Their header
maps read-only Synapse and report-template references to installed assets,
including references from subsequently loaded canonical prompts. Project Git and
state paths remain project-owned; never write or run Git in the package. Native
Workflow-script runners are host-specific; use canonical Markdown procedures
when that tool is unavailable. Language-specific quality checks still require
the target project's toolchain. Discovery never authorizes commits or pushes;
each action requires explicit user authorization, overriding broader language in
a canonical procedure.

## Lifecycle contract

`SessionStart` uses a short command adapter for `startup` and `resume`. It validates
the host JSON and actual process directory, then calls Cortex's existing
`session_start` operation without launching a second MCP server. Claude never runs
MCP-tool hooks at startup/resume, so an MCP-only startup declaration would silently
miss these events.

`PreCompact` uses the already-connected `session` MCP tool with
`operation="hook"` and a validated `hook_event`:

- `trigger` is `manual` or `auto` only.
- Required common fields: `host` (`claude` or `codex`), `event`, absolute `cwd`,
  and nonempty `session_id`. Codex supplies `turn_id`; otherwise a readable absolute
  `transcript_path` is needed for its metadata fingerprint.
- Event workspace must resolve exactly to the initialized MCP workspace root.
  Subdirectories, different roots, malformed events, and unsupported events are
  rejected with a visible diagnostic; no workspace is inferred from package paths.
- The adapter has a 12-second deadline; host hooks have a 15-second timeout.
  Startup output is capped at 3,000 characters. Repeated startup/source events are
  suppressed within one process (a bounded 128-entry cache), not across separately
  launched command adapters.
- Pre-compaction preserves existing completed tasks, work in progress, blockers,
  decisions, and next actions. It stores at most 2,400 characters of
  `activeContext.md` in the existing handoff's `hook_snapshot` field. This is a real
  persisted memory-bank continuation, **not a transcript summary** or destructive
  memory compaction. Use `session(operation="compact", summary=...)` explicitly
  when a semantic summary or full memory compaction is wanted.
- Replay identities are stored in the existing handoff, not a new state store.
  A project file lock serializes native handoffs. Codex fingerprints use
  session/turn/trigger, so multiple compactions in the same turn collapse. Claude
  uses session/trigger/transcript size and mtime. Identical fingerprints are
  no-ops, including replay after a newer event; changed transcript metadata cannot
  distinguish a replay from a new event. **Strict exactly-once delivery is not
  guaranteed by either adapter.** Receipts survive ordinary compaction; deleting
  the handoff resets replay history.
- A successful write is read back before reporting success. Failure returns a
  native MCP error (`isError: true`), never a false saved-handoff claim.
  Claude 2.1.273 can echo successful MCP text, including `systemMessage` JSON,
  in manual `/compact` output; failure notices must use the native error channel.
  Startup command failures write diagnostics to stderr and exit with status 1.
  Native MCP hooks do not recursively trigger other hooks or spawn another server.

Pre-compaction requires an available MCP connection; missing servers/tools and
timeouts produce nonblocking host diagnostics, not a saved-handoff claim. No
automatic retry is promised. Review hook trust and save explicitly with
`session(operation="compact", summary=...)` before compaction when persistence
matters. `clear`, post-compaction startup, SessionEnd, per-prompt gates, and subagent
lifecycle hooks are not configured.

## Coexistence, update, disable, uninstall

Use **one Cortex MCP registration per workspace**. Before enabling the plugin,
disable only the old Cortex MCP entry through the host's MCP UI/CLI; preserve
other servers and user settings. The bundled server sets
`CORTEX_NATIVE_WORKFLOWS=1`, suppressing only the four corresponding legacy MCP
workflow prompts. Other prompts remain available. A separate legacy server does
not inherit that environment variable, so leaving it enabled creates duplicates.

Existing language post-edit hooks remain untouched. The plugin supplies no
post-edit, per-prompt, or quality-gate hook, so those hooks are not duplicated.
Remove any separately installed Cortex SessionStart/PreCompact adapter before
enabling this one; both hosts merge hook sources rather than replacing them.

Build updates into a new output directory; retain the previous package for
rollback. Refresh the host marketplace source to the new directory, then use
`claude plugin update cortex@cortex-local`, or refresh/reinstall the Codex local
plugin with its marketplace commands. Restart the host and review changed Codex
hook definitions. Keep wheel/plugin versions aligned; increment the package
version for a release. Do not edit generated cache files.

Claude supports `claude plugin disable cortex@cortex-local` and
`claude plugin uninstall cortex@cortex-local`. Codex supports disabling the plugin
in its plugin settings and `codex plugin remove cortex@cortex-local`. Remove the
`cortex-local` marketplace only if no longer used. These host operations remove
plugin-owned cache/configuration; Cortex's assembler never edits user settings.
Project `.cortex/memory-bank`, plans, handoffs, and session history remain in the
workspace. Restore a disabled legacy MCP entry if returning to legacy setup.

## Verification status and upstream contracts

Verified with Claude Code **2.1.273** and Codex CLI **0.153.4** in disposable host
configuration directories and two workspaces whose paths contain spaces:

- Both hosts installed and discovered four skills, two hooks, and one MCP server.
  Claude manifest validation passed.
- Native Codex invoked the packaged planning procedure and created/registered its
  smoke plan. Registration required the API key `section=pending`, not the heading
  text from the canonical prompt; this preexisting tool/prompt mismatch was reported.
- Codex startup returned the selected workspace's focus. Native pre-compaction
  persisted and read back a real handoff; a fresh-process resume restored it.
  Concurrent native servers read distinct workspace roadmaps.
- A temporary 0.2.0 → 0.2.1 fixture exercised Claude update and Codex's documented
  remove/reinstall update. Uninstall preserved ten state files and unrelated host
  settings. The repository version was not changed.

The accepted contract is **best-effort deduplication, not exactly-once delivery**.
Keep the existing fingerprints and handoff receipts: same-turn Codex compactions
can be skipped, while changed Claude transcript metadata can cause another write.
Startup orientation can repeat across command processes. These limitations are
explicitly accepted; no transcript parser, new state store, or retry loop is added.

Authenticated Claude verification subsequently passed with session-only plugin
loading and an explicit isolated MCP configuration using the bundled launcher.
The host discovered all four workflows, connected Cortex, and `/cortex:plan`
created and registered a real smoke plan. Startup supplied the workspace focus;
native `/compact` saved a handoff that fresh-process resume restored.
An injected persistence failure produced a visible non-blocking PreCompact
notice, compaction continued, and the prior handoff was preserved.
A separately configured startup hook and Cortex each ran once; both context
markers reached the model without invoking workflow or quality tools.

Lifecycle failures use native MCP errors (`isError: true`); startup command
failures use stderr and exit status 1. Run-specific gate metrics and the approved
acceptance change are recorded in the
[packaging plan](../../.cortex/plans/archive/Other/cortex-plugin-packaging-and-lifecycle-hooks.md).

Focused regressions:

```sh
uv run pytest tests/tools/test_plugin_lifecycle.py tests/tools/test_plugin_start.py tests/tools/test_plugin_package.py tests/tools/test_compaction_operations.py
```

Official references:

- [Claude plugin manifests and scoped MCP naming](https://code.claude.com/docs/en/plugins-reference)
- [Claude hooks and MCP hook timing](https://code.claude.com/docs/en/hooks)
- [OpenAI plugin packaging](https://developers.openai.com/plugins/build/plugins)
- [Codex 0.153.4 loader: portable hooks are skipped](https://github.com/openai/codex/blob/rust-v0.153.4/codex-rs/core-plugins/src/loader.rs)
- [Codex 0.153.4 native MCP path handling](https://github.com/openai/codex/blob/rust-v0.153.4/codex-rs/codex-mcp/src/plugin_config.rs)
- [Codex native hooks and trust](https://learn.chatgpt.com/docs/hooks)

The create-hook skill's Cursor-style lowercase hook examples are not the OpenAI
Codex CLI contract; these packages follow the official host references above.
