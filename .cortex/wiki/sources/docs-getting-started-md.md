# Getting started with Cortex

Use this guide to connect a coding assistant to **your project**. To run the
scripted example in the Cortex repository, go straight to the
[workflow demo](guides/workflows.md#run-the-workflow-demos).

## Connect your client

1. Install [uv](https://docs.astral.sh/uv/) and Git. Cortex requires Python
   3.13 or later. The package includes the `rumdl` Markdown checker.
2. Open your project root in an MCP client. Merge the
   [Cortex entry](../README.md#quick-start) into its project configuration.
   Clients that use a different format need the same command and arguments.
3. Reload the client and read `cortex://health/connection`. A response
   confirms the MCP connection. Read `cortex://structure` and verify
   `structure_info.paths.root` before proceeding. A project launched from
   the wrong directory can pick up another Memory Bank.

The client can supply workspace roots through MCP. If it does not, launch
Cortex with your project as the working directory. Check the location again
when switching repositories.

## Choose the right starting point

| What is in the project? | What to do |
| --- | --- |
| No Memory Bank or Cortex structure | Review and request [initialize](prompts/initialize.md). |
| A legacy `memory-bank/` or `.memory-bank/` directory | Back up the project and review [migrate](prompts/migrate.md). |
| An existing `.cortex/memory-bank/` | Start a session and verify its contents. |
| An incomplete setup | Inspect the reported paths and [troubleshoot](guides/troubleshooting.md#diagnostic-tools) before making changes. |

Requesting `initialize` or `migrate` can immediately add a language-specific
post-edit hook to `.claude/settings.json`. Review the proposed client settings,
optional integrations, and any Git submodule changes. Keep credentials and
private data out of shared Markdown files.

## Start your first session

Ask your assistant to do the following.

> Call `session()`. Read `cortex://context` and `cortex://rules`. Summarize
> the goal, the most recent completed work, and the next eligible task.
> Show which files support your answer. Stop before editing.

A newly initialized project may have no tasks yet. Ask the assistant to
record a short project brief with `manage_file`, then use the
[Plan workflow](guides/workflows.md#create-a-plan) to define a small task
with acceptance criteria. Open a new chat and repeat the request to check
that the assistant can recover the plan.

| To check | Use |
| --- | --- |
| Current project and session | `session()` |
| Contents of a core document | `manage_file(operation="read", file_name="projectBrief.md")` |
| Documentation consistency | `cortex://validation` |
| Workflow readiness | `pipeline_handoff(operation="diagnose")` |
| Which task would run next | `pipeline_handoff(operation="preview", pipeline="implement")` |

If the connection works and a tool is missing, check
[tool visibility](api/tools.md#overview) for your transport and client. Slash commands depend on installed
[client integrations](guides/plugins.md).

## Stable MCP setup (recommended)

The default server uses standard input and output (stdio). It waits for an
MCP client, so an idle terminal after `uv run cortex` is normal. On disconnect
the process exits. The client can start a new process for the next session.

The first Git-based launch may exceed the client's startup timeout while uv
downloads and builds dependencies. Warm the cache in a terminal from the
same directory and environment as the client.

```sh
uvx --from git+https://github.com/igrechuhin/Cortex.git cortex --help
```

The command prints usage and exits. It checks the executable, while the
health resource checks an actual connection. If the client still reports
zero tools, reload its MCP configuration and follow
[connection troubleshooting](guides/troubleshooting.md#issue-mcp-reports-zero-tools).

If your team uses dedicated uv directories, set both `UV_CACHE_DIR` and
`UV_TOOL_DIR` to approved absolute paths in the server environment. Use the
same pair for [plugin builds](guides/plugins.md#build) and startup hooks.

## Other launch options

### Local source

In a Cortex checkout, run `make bootstrap`. The repository's
[.mcp.json](../.mcp.json) runs `uv run cortex` from that directory. To serve
a different project with the same build, launch the absolute path to
`.venv/bin/cortex` with the target project as its working directory.

### HTTP and the stdio bridge

From a Cortex checkout, run `uv run --extra server cortex-bridge` for a
stdio client that needs an HTTP backend. The bridge starts a local child
on port 8000 by default. Use `CORTEX_MCP_PORT` to change that port.
Direct Streamable HTTP uses port 8080 unless configured otherwise. See
[transport configuration](architecture.md#bridge-transport-stdio-vs-httpsse).

### Docker

Build the local image from the Cortex repository. Then run the second
command from the project you want Cortex to manage.

```sh
docker build -t cortex-local .
```

```sh
docker run --rm -i --mount "type=bind,source=$PWD,target=/workspace" -w /workspace cortex-local
```

For an MCP client, pass the absolute project path in the mount argument.
The container can write to the mounted directory. Project-specific toolchains
and host paths may require additional configuration.

### Server directories

The project also has [Smithery](https://smithery.ai/server/@igrechuhin/cortex)
and [Glama](https://glama.ai/mcp/servers/@igrechuhin/cortex) listings.
Review the [Smithery launcher](../smithery.yaml) and the workspace access
your client provides before connecting.
